"""
The `recurring_transactions` table (Phase 6): a RULE that creates real
transactions on a schedule, e.g. "Apartment rent, 1200.00, monthly from Dec 1".

The Android app stores these rules, but its WorkManager worker does nothing
(doWork() just returns success), so no transaction is ever created. Here a
background job turns every due rule into transactions (see
app/services/recurring_generator.py).

SCHEDULE FIELDS
---------------
  start_date      the anchor: the first occurrence (a local DATE, no time)
  run_count       how many occurrences have been generated so far
  next_run_date   the next occurrence = occurrence(start_date, frequency, run_count)

`next_run_date` can be calculated from the other two, so why store it?
Phase 4 said "derive, don't store", but that rule has an exception: the job
must find due rules quickly ("WHERE next_run_date <= today"), which needs an
INDEXED column. It is safe to store here because exactly ONE code path
changes it (the generator, plus schedule edits in the service), and both
always recompute it with occurrence(). A stored copy is fine when you
control every place that writes it.

PARTIAL INDEX
-------------
Index on next_run_date WHERE is_enabled: the job only ever asks for ENABLED
rules, so disabled ones are left out of the index entirely. It's smaller,
and faster to search and maintain.

DELETE RULES
------------
  user_id, category_id, account_id   CASCADE   a rule is a PLAN (like a budget)
Transactions the rule already generated are history. They point back with
ON DELETE SET NULL (see Transaction.recurring_transaction_id), so deleting
the rule keeps them and only forgets where they came from.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, Enum, ForeignKey, Index, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import RecurrenceFrequency, TransactionType

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.user import User


class RecurringTransaction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "recurring_transactions"

    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("run_count >= 0", name="run_count_not_negative"),
        Index(
            "ix_recurring_transactions_due",
            "next_run_date",
            postgresql_where=text("is_enabled"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)

    # What each generated transaction will look like:
    title: Mapped[str] = mapped_column(String(100))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # The SAME PostgreSQL enum type as transactions.type: one type, two tables.
    type: Mapped[TransactionType] = mapped_column(Enum(TransactionType, name="transaction_type"))
    note: Mapped[str | None] = mapped_column(Text)

    # The schedule:
    frequency: Mapped[RecurrenceFrequency] = mapped_column(
        Enum(RecurrenceFrequency, name="recurrence_frequency")
    )
    start_date: Mapped[date] = mapped_column(Date)
    run_count: Mapped[int] = mapped_column(default=0, server_default="0")
    next_run_date: Mapped[date] = mapped_column(Date)

    is_enabled: Mapped[bool] = mapped_column(default=True)

    # For `currency` in responses (same idea as Transaction.currency).
    account: Mapped["Account"] = relationship(lazy="selectin")
    user: Mapped["User"] = relationship(back_populates="recurring_transactions", lazy="raise")

    @property
    def currency(self) -> str:
        return self.account.currency

    def __repr__(self) -> str:
        return f"<RecurringTransaction {self.title!r} {self.frequency} next={self.next_run_date}>"
