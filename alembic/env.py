"""
Alembic environment - runs on every `alembic` command.

What is Alembic? "Git for your database schema": each change is a small Python
file in alembic/versions/, applied in order by `alembic upgrade head`.
Android analogy: Room `Migration(1, 2)` objects, generated for you.

Customized parts are marked "CUSTOMIZED".
"""

from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context

# CUSTOMIZED: our settings and ALL models (importing app.models registers every table).
from app.core.config import settings
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# CUSTOMIZED: the "desired" schema that --autogenerate compares with the real database.
target_metadata = Base.metadata

# CUSTOMIZED: single source of truth for the connection string (.env).
DATABASE_URL = settings.database_url


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """The normal case: connect to the database and apply the changes."""
    # NullPool: a one-off command needs no connection pool.
    connectable = create_engine(DATABASE_URL, poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,  # also detect column TYPE changes
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
