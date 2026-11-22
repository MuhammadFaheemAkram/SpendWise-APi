"""
Logging setup (Phase 7).

Until now the app printed almost nothing. In production, logs are how you
find out what happened, so every log line now carries the REQUEST ID:

    2026-11-22 21:40:01 INFO  [5f2c9a...] app.requests: GET /api/v1/budgets 200 12.4ms

Two formats, chosen with LOG_JSON:
  - text (default, for your terminal): easy to read
  - JSON (for servers / Docker): one JSON object per line, which log tools
    (CloudWatch, Datadog, Loki, ...) can search by field:
        {"time": "...", "level": "INFO", "message": "GET /api/v1/budgets 200 12.4ms",
         "request_id": "5f2c9a...", "method": "GET", "path": "/api/v1/budgets", "status": 200, ...}

HOW THE REQUEST ID REACHES EVERY LOG LINE
-----------------------------------------
The middleware stores it in a ContextVar: a variable that has its own value
per request, even with many requests running at once (each request runs in
its own context, and FastAPI copies the context into the worker thread that
runs a `def` endpoint). RequestIdFilter copies it onto every log record.

Android analogy: Timber with a custom Tree that adds a tag to every line, or
an OkHttp interceptor that adds an id header to every call.

NEVER LOG: passwords, tokens (the Authorization header), full request bodies.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

# "-" when there's no request (startup, the background scheduler).
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

# Attributes every LogRecord has. Anything else was passed with extra={...}
# and is added to the JSON as its own field.
STANDARD_RECORD_FIELDS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "request_id"}


class RequestIdFilter(logging.Filter):
    """Adds `record.request_id` to every log record (a filter can also modify)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True  # True = keep the record


class JsonFormatter(logging.Formatter):
    """One JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        for key, value in record.__dict__.items():
            if key not in STANDARD_RECORD_FIELDS:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


TEXT_FORMAT = "%(asctime)s %(levelname)-5s [%(request_id)s] %(name)s: %(message)s"


def setup_logging(level: str = "INFO", json_format: bool = False) -> None:
    """Configure the ROOT logger once; every `logging.getLogger(__name__)` uses it."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    if json_format:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(TEXT_FORMAT, datefmt="%Y-%m-%d %H:%M:%S"))

    root = logging.getLogger()
    root.handlers = [handler]  # replace, don't add: calling this twice mustn't double every line
    root.setLevel(level)

    # Uvicorn writes its own access line for every request; ours (from the
    # middleware) has the request id and timing, so silence the duplicate.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
