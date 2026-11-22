"""
Application settings, loaded from environment variables or the `.env` file.

Android analogy: BuildConfig / local.properties. Values that change per
environment (dev, test, production) live here, never hard-coded in the code.
"""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# app/core/config.py -> go up 3 levels to reach the project root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Each attribute is read from the env variable with the same (upper-case) name."""

    app_name: str = "SpendWise API"

    # Log every SQL statement. Turn on while learning to SEE what the ORM sends.
    sql_echo: bool = False

    # Required (no default): the app refuses to start without it.
    database_url: str

    # Only needed by the test suite.
    test_database_url: str | None = None

    # Connection pool size. pool_size + max_overflow must be AT LEAST FastAPI's
    # worker-thread count (40), otherwise a burst of requests can deadlock
    # (see app/core/database.py). PostgreSQL allows 100 connections by default.
    db_pool_size: int = 20
    db_max_overflow: int = 20

    # All business endpoints live under this prefix, e.g. /api/v1/categories.
    api_v1_prefix: str = "/api/v1"

    # --- Authentication (Phase 2) -------------------------------------------
    # Secret used to SIGN login tokens. Required, and at least 32 characters:
    # a short key could be guessed by brute force, letting anyone forge tokens.
    jwt_secret_key: str = Field(min_length=32)
    # HS256 = HMAC + SHA-256: the same secret signs and verifies the token.
    jwt_algorithm: str = "HS256"
    # How long a login token stays valid. After that the app must log in again
    # (refresh tokens come with the Android integration in Phase 8).
    access_token_expire_minutes: int = 60
    # Phase 8: how long a refresh token ("stay logged in") lives.
    refresh_token_expire_days: int = 30

    # Only used by scripts/seed_demo_user.py.
    demo_user_password: str | None = None

    # Phase 6: the background job that creates recurring transactions.
    # Tests switch it off (they call the generator directly, with a fake clock).
    recurring_scheduler_enabled: bool = True
    recurring_interval_seconds: int = Field(default=3600, ge=10)

    # Phase 7: logging. LOG_JSON=true for servers/Docker (one JSON object per
    # line, for log tools); false for a readable terminal.
    log_level: str = "INFO"
    log_json: bool = False

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
    )


# One shared instance: `from app.core.config import settings`
settings = Settings()
