# ---------------------------------------------------------------------------
# The SpendWise API as a container image (Phase 7).
#
#   docker build -t spendwise-api .
#
# The same image runs three ways (see docker-compose.yml):
#   api      scripts/start_production.sh       (the default CMD below)
#   migrate  alembic upgrade head              (once, before the api starts)
#   worker   python -m scripts.run_worker      (the recurring-transaction job)
#
# Production (Render, see render.yaml + docs/DEPLOYMENT.md) uses the default
# CMD: migrations, then ONE worker process on Render's $PORT.
#
# Android analogy: the release APK. One build, configured at runtime by
# environment variables instead of by build flavours.
# ---------------------------------------------------------------------------

# Same Python version as development, so "works on my machine" means
# "works in the container" (dev/prod parity).
FROM python:3.15-slim

# PYTHONDONTWRITEBYTECODE: no .pyc files in the image.
# PYTHONUNBUFFERED: print/log lines appear immediately (Docker collects stdout).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# LAYER CACHING: copy requirements.txt and install BEFORE copying the code.
# Docker reuses this (slow) layer as long as requirements.txt is unchanged,
# so a code-only change rebuilds in seconds.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
COPY scripts ./scripts

# Never run as root inside the container: if the app is ever compromised,
# the attacker gets a powerless user, not root.
RUN useradd --create-home --uid 1000 appuser
USER appuser

EXPOSE 8000

# Docker marks the container "unhealthy" if /health stops answering.
# It reads PORT because Render picks the port (10000), not us.
# (Render itself ignores this and uses healthCheckPath from render.yaml.)
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"

# The start script: `alembic upgrade head` (unless RUN_MIGRATIONS=false), then
# `exec fastapi run` on 0.0.0.0:$PORT with $WEB_CONCURRENCY worker processes
# (default 1). Each process has its own 40 threads and 20+20 DB connections,
# so N processes can use up to N x 40 connections (LEARNING_NOTES, pool sizing).
# JSON form + `exec` in the script = the server is PID 1 and gets SIGTERM.
CMD ["bash", "scripts/start_production.sh"]
