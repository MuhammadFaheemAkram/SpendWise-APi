"""
Application entry point.

Run (project root, virtual env active):
    fastapi dev app/main.py --port 8001

Docs:  http://127.0.0.1:8001/docs   (port 8001 so it can run next to movie-explorer-api on 8000)
"""

from fastapi import FastAPI

from app.api.router import api_router
from app.api.routes import health
from app.core.config import settings
from app.core.exceptions import register_exception_handlers

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Personal finance backend for the SpendWise Android app (FastAPI + PostgreSQL).",
)

register_exception_handlers(app)
app.include_router(health.router)
app.include_router(api_router, prefix=settings.api_v1_prefix)
