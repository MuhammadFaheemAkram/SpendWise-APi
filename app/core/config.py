"""
Application settings, loaded from environment variables or the `.env` file.

Android analogy: BuildConfig / local.properties. Values that change per
environment (dev, test, production) live here, never hard-coded in the code.
"""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# app/core/config.py -> go up 3 levels to reach the project root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Each attribute is read from the env variable with the same (upper-case) name."""

    app_name: str = "SpendWise API"

    # Log every SQL statement. Turn on while learning to SEE what the ORM sends.
    sql_echo: bool = False

    # Required (no default): the app refuses to start without it.
    # Cloud URLs (Neon, Render, ...) can be pasted as they are: see
    # `use_psycopg_driver` below.
    database_url: str

    # Only needed by the test suite.
    test_database_url: str | None = None

    # Connection pool size. pool_size + max_overflow must be AT LEAST FastAPI's
    # worker-thread count (40), otherwise a burst of requests can deadlock
    # (see app/core/database.py). PostgreSQL allows 100 connections by default.
    # Production (Neon free): use the DIRECT connection string (no "-pooler"),
    # which allows ~100 connections, and run ONE worker process on Render
    # (WEB_CONCURRENCY=1), so 20 + 20 = 40 at most. See docs/DEPLOYMENT.md.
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

    # hide_input_in_errors=True (production): if a setting is invalid, the
    # error must NOT print the values - they include the database password and
    # the JWT secret, and server logs get shared and screenshotted.
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
    )

    @field_validator("database_url", "test_database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str | None) -> str | None:
        """
        Make sure the URL tells SQLAlchemy to use psycopg 3 (our driver).

        Cloud databases (Neon, Render, Supabase, ...) give you a URL like
            postgresql://user:pass@host/db      or   postgres://user:pass@host/db
        but SQLAlchemy needs the driver name in it:
            postgresql+psycopg://user:pass@host/db
        Without it SQLAlchemy looks for the OLD driver (psycopg2, not installed)
        and the server crashes at startup. So we fix the prefix here and you
        can paste the URL exactly as the provider shows it.
        (Same fix as movie-explorer-api.)
        """
        if url is None:
            return None

        if url.startswith("postgres://"):
            # "postgres://" is an old alias; SQLAlchemy doesn't accept it at all.
            return "postgresql+psycopg://" + url[len("postgres://"):]

        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://"):]

        # Already "postgresql+psycopg://..." (our local .env) -> keep as is.
        return url


# One shared instance: `from app.core.config import settings`
settings = Settings()
