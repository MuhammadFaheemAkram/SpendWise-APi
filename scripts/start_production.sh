#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# How the API container starts (the Docker image's CMD, see Dockerfile).
#
# Used in three places:
#   Render (production)   migrations + 1 worker process, port from $PORT
#   docker compose (local) the `migrate` service already ran the migrations,
#                         so compose sets RUN_MIGRATIONS=false, WEB_CONCURRENCY=2
#   AWS EC2 (systemd)     deploy/ec2/deploy.sh runs the migrations, so the
#                         unit sets RUN_MIGRATIONS=false, HOST=127.0.0.1
#                         (only Nginx on the same machine may talk to us) and
#                         ROOT_PATH=/spendwise (Nginx serves us under that path)
#
# Locally without Docker you keep using `fastapi dev app/main.py --port 8001`.
# ---------------------------------------------------------------------------

# Stop at the first failing command: a failed migration must NOT be followed
# by an API starting against the wrong tables.
set -e

# 1) Bring the database tables up to date (like Room migrations).
#    Safe to run on every start: Alembic only applies migrations the database
#    hasn't seen yet (it remembers them in the `alembic_version` table).
#    Why here and not in a separate step? Render's free plan has no
#    "pre-deploy command" and no one-off jobs, so the container does it
#    itself before it starts serving.
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "Running database migrations..."
    alembic upgrade head
fi

# 2) Start the web server in production mode (`fastapi run` = no auto-reload).
#    --host $HOST                default 0.0.0.0 = listen on all interfaces, so
#                                Render's router (or Docker's port mapping) can
#                                reach us. EC2 uses 127.0.0.1: Nginx is in front.
#    --port $PORT                Render chooses the port and puts it in PORT.
#    --workers $WEB_CONCURRENCY  worker PROCESSES. Each one has its own 40
#                                threads + 20+20 DB connections + its own
#                                scheduler thread. Render free = 0.1 CPU and
#                                512 MB, so 1 is the right number there.
#    --root-path $ROOT_PATH      the path prefix a proxy serves us under. EC2:
#                                "/spendwise" (Nginx strips it, the app still
#                                needs it for Swagger and redirects). Empty
#                                everywhere else.
#    --forwarded-allow-ips "*"   trust Render's proxy headers (it terminates
#                                HTTPS and forwards plain HTTP to us), so the
#                                app knows the request was really https://.
#    exec                        replace this shell with the server, so the
#                                stop signal (SIGTERM) reaches it directly and
#                                it shuts down gracefully (scheduler included).
echo "Starting the API on ${HOST:-0.0.0.0}:${PORT:-8000}${ROOT_PATH:+ (root path $ROOT_PATH)} with ${WEB_CONCURRENCY:-1} worker(s)..."
exec fastapi run app/main.py \
    --host "${HOST:-0.0.0.0}" \
    --port "${PORT:-8000}" \
    --root-path "${ROOT_PATH:-}" \
    --workers "${WEB_CONCURRENCY:-1}" \
    --forwarded-allow-ips "*"
