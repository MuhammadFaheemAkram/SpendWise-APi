"""
The `users` table (Phase 2).

Every category, account (and later transaction, budget ...) belongs to exactly
one user through a `user_id` foreign key. That is "multi-user ownership": the
API only ever shows a user their OWN rows.
"""

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.budget import Budget
    from app.models.category import Category
    from app.models.recurring_transaction import RecurringTransaction
    from app.models.transaction import Transaction


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    __table_args__ = (
        CheckConstraint("budget_start_day BETWEEN 1 AND 28", name="budget_start_day_range"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso_code"),
    )

    # Stored lower-case (the schema normalizes it), so a plain UNIQUE constraint
    # is enough to stop "Ali@x.com" and "ali@x.com" from both registering.
    # 320 = the maximum length of an email address.
    email: Mapped[str] = mapped_column(String(320), unique=True)

    full_name: Mapped[str] = mapped_column(String(100))

    # NEVER the password itself - only its Argon2 hash (see app/core/security.py).
    hashed_password: Mapped[str] = mapped_column(String(255))

    # A disabled account can't use the API (403), but its data is kept.
    is_active: Mapped[bool] = mapped_column(default=True)

    # Phase 5: the user's IANA time zone, e.g. "Asia/Karachi". It decides where
    # a month starts and ends for budgets, the dashboard and reports (see
    # app/core/months.py). Stored on the user, not sent with each request, so
    # background jobs (Phase 6) can use it too, with no request around.
    # server_default: PostgreSQL fills 'UTC' into rows that already exist, so
    # the migration needs no backfill step (compare with Phase 2's user_id).
    time_zone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")

    # Phase 7: per-user SETTINGS (GET / PATCH /api/v1/settings).
    # Only settings the SERVER needs live here. Dark mode is a per-device
    # display choice and stays on the phone (DataStore), like the Android
    # app's demoDataInitialized flag.
    #
    # Default currency for new accounts, new budgets and reports.
    currency: Mapped[str] = mapped_column(String(3), default="USD", server_default="USD")
    # Day of the month a budget month starts (1-28); see app/core/months.py.
    budget_start_day: Mapped[int] = mapped_column(default=1, server_default="1")
    # Stored for later push reminders (e.g. "rent is due tomorrow").
    notifications_enabled: Mapped[bool] = mapped_column(default=True, server_default="true")

    # One user -> many categories / accounts.
    # passive_deletes=True: deleting a user lets PostgreSQL's ON DELETE CASCADE
    # remove their rows, instead of SQLAlchemy loading every row first.
    # lazy="raise": we never want to load a user's whole list by accident;
    # repositories query categories/accounts explicitly (filtered by user_id).
    categories: Mapped[list["Category"]] = relationship(
        back_populates="user", passive_deletes=True, lazy="raise"
    )
    accounts: Mapped[list["Account"]] = relationship(
        back_populates="user", passive_deletes=True, lazy="raise"
    )
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="user", passive_deletes=True, lazy="raise"
    )
    budgets: Mapped[list["Budget"]] = relationship(
        back_populates="user", passive_deletes=True, lazy="raise"
    )
    recurring_transactions: Mapped[list["RecurringTransaction"]] = relationship(
        back_populates="user", passive_deletes=True, lazy="raise"
    )

    def __repr__(self) -> str:
        return f"<User {self.email!r}>"
