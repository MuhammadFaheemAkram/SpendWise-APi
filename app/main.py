"""
Application entry point.

Run (project root, virtual env active):
    fastapi dev app/main.py --port 8001

Docs:  http://127.0.0.1:8001/docs   (port 8001 so it can run next to movie-explorer-api on 8000)

LIFESPAN (Phase 6): code that runs once when the app starts (before the
first request) and once when it stops. Everything before `yield` is
startup, everything after it is shutdown. We use it to start and stop the
recurring-transaction scheduler. (Android analogy: Application.onCreate(),
plus a clean shutdown that Android never guarantees.)
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_router
from app.api.routes import health
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import request_context_middleware
from app.core.scheduler import RecurringScheduler

# Phase 7: configure logging FIRST, so everything below can log.
setup_logging(settings.log_level, settings.log_json)


# `async def` only because FastAPI's lifespan API is async; nothing here awaits.
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    scheduler = None
    if settings.recurring_scheduler_enabled:
        scheduler = RecurringScheduler(SessionLocal, settings.recurring_interval_seconds)
        scheduler.start()
    yield  # the app serves requests while we're paused here
    if scheduler is not None:
        scheduler.stop()


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    version="0.1.0",
    description="Personal finance backend for the SpendWise Android app (FastAPI + PostgreSQL).",
)

register_exception_handlers(app)
# Phase 7: request id + one log line per request (app/core/middleware.py).
app.middleware("http")(request_context_middleware)
app.include_router(health.router)
app.include_router(api_router, prefix=settings.api_v1_prefix)

# EC2, behind https://<domain>/<app>/: Swagger's Authorize posts to the login
# URL under that prefix, not the site's root (app/core/openapi_paths.py).
from app.core.openapi_paths import serve_openapi_with_prefix  # noqa: E402

serve_openapi_with_prefix(app)
