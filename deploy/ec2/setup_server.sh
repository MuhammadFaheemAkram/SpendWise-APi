#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# ONE-TIME setup of a fresh Ubuntu EC2 instance for the SpendWise API.
# Safe to run again: every step checks first and skips what's already done.
#
# On the server (as the default `ubuntu` user):
#     curl -fsSLO https://raw.githubusercontent.com/MuhammadFaheemAkram/SpendWise-APi/main/deploy/ec2/setup_server.sh
#     sudo bash setup_server.sh
#
# Optional settings (put them before `bash`, e.g. sudo DOMAIN=api.example.com bash setup_server.sh):
#     DOMAIN     the name Nginx answers to. Default: <public-ip>.sslip.io,
#                read from the instance metadata (a free domain that points
#                to your IP, good enough for an HTTPS certificate)
#     REPO_URL   default: the public GitHub repository
#     BRANCH     default: main
#     SKIP_SWAP  1 = don't create a swap file
#
# What it does (each step is explained in docs/DEPLOY_EC2.md):
#   1. system updates + git, Nginx, certbot
#   2. a 2 GB swap file (safety net for the 1 GB t3.micro)
#   3. uv (installs Python 3.15 without compiling it)
#   4. the `spendwise` system user
#   5. the code in /opt/spendwise/spendwise-api + its virtual environment
#   6. /etc/spendwise/spendwise.env (secrets, you fill it in)
#   7. the systemd services (API + worker)
#   8. the Nginx site
#   9. the first deploy, if the secrets are already filled in
# ---------------------------------------------------------------------------

set -euo pipefail   # stop on errors, on unset variables, and on failures inside pipes

REPO_URL="${REPO_URL:-https://github.com/MuhammadFaheemAkram/SpendWise-APi.git}"
BRANCH="${BRANCH:-main}"
APP_USER="spendwise"
APP_HOME="/opt/spendwise"
APP_DIR="$APP_HOME/spendwise-api"
ENV_DIR="/etc/spendwise"
ENV_FILE="$ENV_DIR/spendwise.env"
PYTHON_VERSION="3.15"

step() { echo; echo "==> $*"; }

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

# ---------------------------------------------------------------- 1. packages
step "1/9 System updates and packages (git, nginx, certbot)"
export DEBIAN_FRONTEND=noninteractive   # never stop to ask questions
apt-get update -q
apt-get upgrade -y -q
apt-get install -y -q git curl ca-certificates nginx certbot python3-certbot-nginx jq

# ------------------------------------------------------------------- 2. swap
# A t3.micro has 1 GB of RAM. Swap = disk space the kernel can use when RAM
# runs out. Slow, but far better than the kernel killing the API (OOM killer)
# during a `pip install` peak. swappiness=10: use it only when really needed.
step "2/9 Swap file"
if [ "${SKIP_SWAP:-0}" = "1" ]; then
    echo "SKIP_SWAP=1, skipping."
elif swapon --show | grep -q .; then
    echo "Swap already exists:"; swapon --show
else
    fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo "/swapfile none swap sw 0 0" >> /etc/fstab   # keep it after a reboot
    echo "vm.swappiness=10" > /etc/sysctl.d/99-swappiness.conf
    sysctl -q vm.swappiness=10
    echo "Created a 2 GB swap file."
fi

# --------------------------------------------------------------------- 3. uv
# Ubuntu's own Python is older than the 3.15 we develop with. uv downloads a
# ready-made Python 3.15 (no compiling) and installs packages fast and with
# little memory.
step "3/9 uv (Python installer and package manager)"
if command -v uv >/dev/null 2>&1; then
    echo "uv already installed: $(uv --version)"
else
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
fi

# -------------------------------------------------------------- 4. app user
# A SYSTEM user: no password, no login shell, no sudo. The API runs as this
# user, so a compromised API can't touch the rest of the server.
step "4/9 The '$APP_USER' system user"
if id "$APP_USER" >/dev/null 2>&1; then
    echo "User exists."
else
    useradd --system --create-home --home-dir "$APP_HOME" --shell /usr/sbin/nologin "$APP_USER"
    echo "Created user $APP_USER (home $APP_HOME)."
fi

# Run a command as the app user, with its own HOME (where uv keeps Python).
as_app() { sudo -u "$APP_USER" -H "$@"; }

# ------------------------------------------------------------- 5. code + venv
step "5/9 Code and virtual environment"
if [ -d "$APP_DIR/.git" ]; then
    echo "Code already cloned in $APP_DIR (deploy.sh updates it)."
else
    as_app git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi
if [ -x "$APP_DIR/.venv/bin/python" ]; then
    echo "Virtual environment exists: $("$APP_DIR/.venv/bin/python" --version)"
else
    as_app uv venv --python "$PYTHON_VERSION" "$APP_DIR/.venv"
fi
as_app uv pip install --quiet --python "$APP_DIR/.venv/bin/python" -r "$APP_DIR/requirements.txt"
echo "Packages installed."

# ---------------------------------------------------------------- 6. secrets
step "6/9 Secrets file $ENV_FILE"
mkdir -p "$ENV_DIR"
if [ -f "$ENV_FILE" ]; then
    echo "Exists (not touched)."
else
    cp "$APP_DIR/deploy/ec2/spendwise.env.example" "$ENV_FILE"
    echo "Created from the template. You must fill it in (see the end of this output)."
fi
# root may write, the spendwise group may read, nobody else sees it.
chown root:"$APP_USER" "$ENV_DIR" "$ENV_FILE"
chmod 750 "$ENV_DIR"
chmod 640 "$ENV_FILE"

# ---------------------------------------------------------------- 7. systemd
step "7/9 systemd services"
cp "$APP_DIR/deploy/ec2/spendwise-api.service" /etc/systemd/system/
cp "$APP_DIR/deploy/ec2/spendwise-worker.service" /etc/systemd/system/
systemctl daemon-reload                      # re-read the unit files
systemctl enable spendwise-api spendwise-worker   # start at every boot
echo "Enabled spendwise-api and spendwise-worker."

# ------------------------------------------------------------------ 8. nginx
step "8/9 Nginx site"
if [ -z "${DOMAIN:-}" ]; then
    # Ask the instance metadata service (IMDSv2: get a token first, then use it).
    # 169.254.169.254 is only reachable from inside the instance.
    token=$(curl -sf -X PUT "http://169.254.169.254/latest/api/token" \
        -H "X-aws-ec2-metadata-token-ttl-seconds: 60" || true)
    public_ip=$(curl -sf -H "X-aws-ec2-metadata-token: $token" \
        "http://169.254.169.254/latest/meta-data/public-ipv4" || true)
    if [ -z "$public_ip" ]; then
        echo "Couldn't read the public IP. Run again with DOMAIN=... in front of bash."
        exit 1
    fi
    DOMAIN="${public_ip//./-}.sslip.io"   # 3.120.45.6 -> 3-120-45-6.sslip.io
    # sslip.io also understands the dotted spelling (3.120.45.6.sslip.io).
    # Nginx answers to BOTH, so `certbot --nginx -d` finds this site with
    # either one. (With only the dashed name, a certificate requested for the
    # dotted name failed: "Could not automatically find a matching server block".)
    SERVER_NAMES="$DOMAIN ${public_ip}.sslip.io"
fi
SERVER_NAMES="${SERVER_NAMES:-$DOMAIN}"
SITE=/etc/nginx/sites-available/spendwise
if [ -f "$SITE" ]; then
    # Certbot adds the HTTPS part to this file, so never overwrite it.
    echo "Site exists (not touched). To change the domain: delete $SITE and run me again."
else
    sed "s/__DOMAIN__/$SERVER_NAMES/g" "$APP_DIR/deploy/ec2/nginx-spendwise.conf" > "$SITE"
    echo "Created the site for: $SERVER_NAMES"
fi
ln -sf "$SITE" /etc/nginx/sites-enabled/spendwise
rm -f /etc/nginx/sites-enabled/default        # Ubuntu's "Welcome to nginx" page
nginx -t -q                                   # check the config before using it
systemctl enable --now nginx                  # running now and after every reboot
systemctl reload nginx                        # pick up the new site

# -------------------------------------------------------- 9. first deploy?
step "9/9 First deploy"
if grep -q "paste-a-generated-value-here\|ep-xxxx" "$ENV_FILE"; then
    cat <<EOF
The secrets file still has placeholder values, so nothing was started yet.

Next steps:
  1. sudo nano $ENV_FILE          (DATABASE_URL + JWT_SECRET_KEY)
  2. sudo bash $APP_DIR/deploy/ec2/deploy.sh
  3. sudo certbot --nginx -d $(grep -m1 -o 'server_name [^;]*' "$SITE" | cut -d' ' -f2)
EOF
else
    bash "$APP_DIR/deploy/ec2/deploy.sh"
    echo
    echo "HTTPS: sudo certbot --nginx -d $(grep -m1 -o 'server_name [^;]*' "$SITE" | cut -d' ' -f2)"
fi
