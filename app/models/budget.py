"""
The `budgets` table (Phase 4): a spending LIMIT for one category in one month.

    "Food, 2026-11, limit 600.00 USD"

STORED vs DERIVED
-----------------
The Android BudgetEntity stores BOTH `limitAmount` and `spentAmount`. But
`spentAmount` is a copy of information that already lives in `transactions`,
and nothing updates it when a transaction is added, edited or deleted, so it
goes stale. Here only what the USER decides is stored:

    stored:  category, month, limit_amount, currency
    derived: spent, remaining, progress, is_over_budget  (calculated on every read)

ONE BUDGET PER CATEGORY PER MONTH
---------------------------------
UniqueConstraint(user_id, month, category_id) makes PostgreSQL refuse a second
"Food / 2026-11" budget for the same user. The COLUMN ORDER matters too: a
unique constraint is backed by an index, and an index on (user_id, month, ...)
also serves the most common query, "my budgets for 2026-11"
(WHERE user_id = ? AND month = ?). In the order (user_id, category_id, month)
it couldn't help that query, because month would come after category_id.

DELETE RULES - chosen per relationship
--------------------------------------
  user_id      CASCADE   deleting a user deletes their budgets
  category_id  CASCADE   deleting a category deletes its budgets

Compare with transactions, where category_id is NO ACTION (409 while used).
A transaction is financial HISTORY and must never disappear as a side effect.
A budget is a PLAN for a category; without the category it means nothing.
(A category that still has transactions can't be deleted anyway.)

MONTH = first day of the month (DATE), e.g. 2026-11-01. A CHECK constraint
guarantees day 1, so "2026-11-15" can never sneak in from another writer.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class Budget(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "budgets"

    __table_args__ = (
        UniqueConstraint("user_id", "month", "category_id"),
        CheckConstraint("limit_amount > 0", name="limit_amount_positive"),
        CheckConstraint("EXTRACT(DAY FROM month) = 1", name="month_is_first_day"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso_code"),
    )

    # No separate index on user_id: the unique constraint's index STARTS with
    # user_id, so it already serves "WHERE user_id = ?".
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    # Indexed so deleting a category can find its budgets quickly (the cascade).
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), index=True
    )

    month: Mapped[date] = mapped_column(Date)

    # Called limit_amount, not limit: LIMIT is an SQL keyword.
    limit_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    # Only EXPENSE transactions in accounts with THIS currency count as "spent":
    # adding 10 EUR to a USD budget as if it were 10 USD would be wrong.
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    user: Mapped["User"] = relationship(back_populates="budgets", lazy="raise")

    def __repr__(self) -> str:
        return f"<Budget {self.month:%Y-%m} {self.limit_amount} {self.currency}>"
