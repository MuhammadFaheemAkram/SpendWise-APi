"""
The `accounts` table: where money is kept (Cash, Bank, Wallet).

MONEY RULE FOR THE WHOLE PROJECT
--------------------------------
Never store money in a float/Double. Binary floating point cannot represent
most decimal fractions exactly:

    >>> 0.1 + 0.2
    0.30000000000000004

The Android app currently uses Double; this backend fixes that with
PostgreSQL NUMERIC(12, 2) <-> Python `Decimal`:
  - 12 = total digits, 2 = digits after the point -> up to 9,999,999,999.99
  - exact arithmetic: Decimal("0.10") + Decimal("0.20") == Decimal("0.30")
"""

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Enum, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import AccountType

if TYPE_CHECKING:
    from app.models.user import User


class Account(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "accounts"

    __table_args__ = (
        UniqueConstraint("user_id", "name"),  # account names are unique PER USER
        # Rules PostgreSQL enforces for ANY writer (API, script, pgAdmin):
        CheckConstraint("opening_balance >= 0", name="opening_balance_not_negative"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso_code"),  # ~ = regex match
    )

    # Owner (see Category.user_id for the reasoning).
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    name: Mapped[str] = mapped_column(String(50))
    type: Mapped[AccountType] = mapped_column(Enum(AccountType, name="account_type"))

    # The balance when the account was added to the app. The CURRENT balance is
    # never stored: it is calculated from transactions on every read
    # (AccountRepository.list_balances, Phase 4), so it can never get out of sync.
    opening_balance: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    # ISO 4217 code: "USD", "EUR", "PKR".
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    user: Mapped["User"] = relationship(back_populates="accounts", lazy="raise")

    def __repr__(self) -> str:
        return f"<Account {self.name!r} {self.type} {self.opening_balance} {self.currency}>"
