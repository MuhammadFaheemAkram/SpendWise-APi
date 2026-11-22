"""
The `transactions` table (Phase 3): every income or expense the user records.

    transaction ──> category   (what it was for: "Food", "Salary")
    transaction ──> account    (where the money went: "Cash", "Bank")
    transaction ──> user       (who owns it)

FOREIGN KEY DELETE RULES - three different choices, on purpose
---------------------------------------------------------------
  user_id      ON DELETE CASCADE    deleting a user deletes their transactions
  category_id  (default NO ACTION)  a category can't be deleted while used
  account_id   (default NO ACTION)  an account can't be deleted while used
  recurring_transaction_id  ON DELETE SET NULL  (Phase 6) deleting the RULE keeps
               the transactions it created; they just forget where they came from

Why NO ACTION and not RESTRICT (the Android Room schema uses RESTRICT)?
Both refuse to delete a category that transactions point to. The difference
is WHEN PostgreSQL checks:
  - RESTRICT checks immediately, in the middle of a statement.
  - NO ACTION checks at the END of the statement.
When a whole USER is deleted, PostgreSQL cascades to their categories AND
their transactions in the same statement. With RESTRICT, deleting the
categories fails before the transactions are gone ("still referenced").
With NO ACTION, by the end of the statement the transactions are deleted
too, so the check passes. tests/test_transactions.py proves this.

The friendly "this category is used by 3 transactions" 409 message comes from
the service, which checks before deleting. The foreign key is the safety net.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import TransactionType

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.user import User


class Transaction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "transactions"

    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        # COMPOSITE INDEX for the most common query:
        #   WHERE user_id = ? ORDER BY occurred_at DESC LIMIT 20
        # One index on (user_id, occurred_at) serves both the filter and the
        # sort, so PostgreSQL reads just the 20 rows it needs instead of
        # sorting every transaction the user has.
        Index("ix_transactions_user_id_occurred_at", "user_id", "occurred_at"),
        # IDEMPOTENCY (Phase 6): a rule can create AT MOST ONE transaction per
        # occurrence date. If the job runs twice (a retry, two servers), the
        # second INSERT hits this constraint and is skipped (ON CONFLICT DO
        # NOTHING), so no duplicate rent payment can ever appear.
        # Manual transactions have NULL in both columns, and PostgreSQL treats
        # NULLs as distinct, so they never conflict with each other.
        UniqueConstraint("recurring_transaction_id", "occurrence_date"),
        # A generated transaction always knows its occurrence date.
        # GOTCHA (found by a test): the first version said "both set or both
        # empty". But deleting the rule sets recurring_transaction_id to NULL
        # (ON DELETE SET NULL) and leaves occurrence_date, which broke that
        # rule, so PostgreSQL refused to delete the rule at all. A CHECK
        # constraint must allow every state the delete rules can produce.
        CheckConstraint(
            "recurring_transaction_id IS NULL OR occurrence_date IS NOT NULL",
            name="generated_has_occurrence_date",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    # PostgreSQL does NOT index foreign key columns automatically. These
    # indexes make "is this category/account used?" and filtering fast.
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("categories.id"), index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)

    title: Mapped[str] = mapped_column(String(100))

    # Always POSITIVE. Whether it's money in or out is stored in `type`.
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    type: Mapped[TransactionType] = mapped_column(Enum(TransactionType, name="transaction_type"))

    # WHEN the money moved (chosen by the user), as opposed to created_at
    # (when the row was saved). TIMESTAMPTZ: stored in UTC, sent with an offset.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    note: Mapped[str | None] = mapped_column(Text)

    # Phase 6: set only on transactions CREATED BY a recurring rule.
    # No separate index: the unique constraint above starts with this column.
    recurring_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("recurring_transactions.id", ondelete="SET NULL")
    )
    # Which occurrence of the rule this is (the user's local date), for idempotency.
    occurrence_date: Mapped[date | None] = mapped_column(Date)

    # Loaded together with transactions (one extra query for a whole page), so
    # the response can include the account's currency.
    account: Mapped["Account"] = relationship(lazy="selectin")
    user: Mapped["User"] = relationship(back_populates="transactions", lazy="raise")

    @property
    def currency(self) -> str:
        """A transaction is always in its account's currency (not stored twice)."""
        return self.account.currency

    def __repr__(self) -> str:
        return f"<Transaction {self.title!r} {self.type} {self.amount}>"
