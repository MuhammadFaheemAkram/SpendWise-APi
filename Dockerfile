# ---------------------------------------------------------------------------
# The SpendWise API as a container image (Phase 7).
#
#   docker build -t spendwise-api .
#
# The same image runs three ways (see docker-compose.yml):
#   api      fastapi run ...                   (the default CMD below)
#   migrate  alembic upgrade head              (once, before the api starts)
#   worker   python -m scripts.run_worker      (the recurring-transaction job)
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
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

# `fastapi run` = production mode (no auto-reload). 2 worker PROCESSES, each
# with its own 40-thread pool and its own 20+20 database connections, so
# this container can use up to 80 connections (see LEARNING_NOTES, pool sizing).
CMD ["fastapi", "run", "app/main.py", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
