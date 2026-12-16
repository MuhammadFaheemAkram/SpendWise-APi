#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# DEPLOY the latest code from GitHub to this EC2 server.
#
# On the server:        sudo bash /opt/spendwise/spendwise-api/deploy/ec2/deploy.sh
# From your Mac:        ssh spendwise-ec2 'sudo bash /opt/spendwise/spendwise-api/deploy/ec2/deploy.sh'
#
# The steps are what Render did for us on every push, written out by hand:
#   1. pull the new code         (git, fast-forward only)
#   2. install new packages      (uv pip install -r requirements.txt)
#   3. migrate the database      (alembic upgrade head, ONCE, before the restart)
#   4. restart the services      (systemd: API + worker)
#   5. check it's healthy        (GET /health, else show the logs and fail)
#
# Downtime: the restart takes a few seconds, and requests in that window
# fail. Fine for learning; zero-downtime deploys come with Docker/two
# instances later (see docs/DEPLOY_EC2.md).
# ---------------------------------------------------------------------------

set -euo pipefail

APP_USER="spendwise"
APP_DIR="/opt/spendwise/spendwise-api"
ENV_FILE="/etc/spendwise/spendwise.env"
BRANCH="${BRANCH:-main}"
HEALTH_URL="http://127.0.0.1:8000/health"

step() { echo; echo "==> $*"; }
as_app() { sudo -u "$APP_USER" -H "$@"; }

if [ "$(id -u)" -ne 0 ]; then
    echo "Run me with sudo: sudo bash $0"
    exit 1
fi

# Work from "/" (readable by everyone), NOT from the folder you started me in.
# Commands below run as the `spendwise` user and inherit this directory.
# Started from /home/ubuntu (private on Ubuntu: drwxr-x---), `uv` failed with
# "failed to open file /home/ubuntu/uv.toml: Permission denied", because it
# looks for a config file in the current directory.
cd /

if grep -q "paste-a-generated-value-here\|ep-xxxx" "$ENV_FILE"; then
    echo "$ENV_FILE still has placeholder values. Fill it in first: sudo nano $ENV_FILE"
    exit 1
fi

# ------------------------------------------------------------------ 1. code
step "1/5 Pull the latest '$BRANCH' from GitHub"
before=$(as_app git -C "$APP_DIR" rev-parse --short HEAD)
as_app git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
# --ff-only: refuse if the server's copy was edited or history was rewritten,
# instead of silently mixing changes. (Never edit code on the server.)
as_app git -C "$APP_DIR" merge --quiet --ff-only "origin/$BRANCH"
after=$(as_app git -C "$APP_DIR" rev-parse --short HEAD)
if [ "$before" = "$after" ]; then
    echo "Already up to date at $after (restarting anyway)."
else
    echo "$before -> $after:"
    as_app git -C "$APP_DIR" log --oneline "$before..$after"
fi

# -------------------------------------------------------------- 2. packages
step "2/5 Install packages"
as_app uv pip install --quiet --python "$APP_DIR/.venv/bin/python" -r "$APP_DIR/requirements.txt"
echo "Done."

# ------------------------------------------------------------ 3. migrations
# Here and not in the start script: with the API split into a service and a
# worker, exactly ONE place should migrate, and BEFORE the new code starts.
step "3/5 Database migrations"
# systemd-run = run this one command the way systemd runs our services: same
# user, same folder, and the env file read by SYSTEMD's parser.
#
# Why not `set -a; . $ENV_FILE` in bash? Bash would treat the file as a
# script. Neon's URL ends in "?sslmode=require&channel_binding=require", and
# in bash "&" means "run in the background": DATABASE_URL was silently set in
# a background process only, and alembic failed with "database_url Field
# required". (A "$" in a password would break it too.) systemd reads the file
# as plain KEY=value lines, so the migration now sees exactly what the API sees.
#   --wait --pipe  wait for it, show its output here, return its exit code
#   --collect      clean up the temporary unit even if it fails
systemd-run --quiet --wait --pipe --collect \
    --uid="$APP_USER" --gid="$APP_USER" \
    --working-directory="$APP_DIR" \
    --property=EnvironmentFile="$ENV_FILE" \
    "$APP_DIR/.venv/bin/alembic" upgrade head

# --------------------------------------------------------------- 4. restart
step "4/5 Restart the services"
systemctl restart spendwise-api spendwise-worker
echo "Restarted spendwise-api and spendwise-worker."

# ---------------------------------------------------------------- 5. health
step "5/5 Health check"
for _ in $(seq 1 30); do
    if body=$(curl -sf "$HEALTH_URL"); then
        if grep -q '"database":"ok"' <<< "$body"; then
            echo "Healthy: $body"
            echo
            echo "Deployed $after. Logs: sudo journalctl -u spendwise-api -f"
            domain=$(grep -m1 -o 'server_name [^;]*' /etc/nginx/sites-available/apis 2>/dev/null | awk '{print $2}' || true)
            if [ -n "$domain" ]; then
                echo "Public URL: https://$domain/spendwise/   (docs: /spendwise/docs)"
            fi
            exit 0
        fi
    fi
    sleep 2
done

echo "NOT healthy after 60 s. Last response: ${body:-none}"
echo "--- last API log lines:"
journalctl -u spendwise-api -n 40 --no-pager || true
exit 1
