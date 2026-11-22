"""
Request / response shapes for accounts.

Android DTO this matches: AccountDto(id, name, type, balanceAmount, currency).
We call the field `openingBalance` because that is what it really is: the
CURRENT balance is calculated from transactions (Phase 4) and sent as `balance`.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from pydantic import Field

from app.models.enums import AccountType
from app.schemas.common import CamelModel, CurrencyCode, Money, Name

# Imported only for the type checker / editor, not when the app runs:
# app.repositories already imports app.schemas (TransactionFilters), so a
# real import here would be circular.
if TYPE_CHECKING:
    from app.repositories import AccountBalance


class AccountCreate(CamelModel):
    """Body of POST /accounts."""

    name: Name = Field(examples=["Bank"])
    type: AccountType = Field(examples=["BANK"])
    # ge=0: same rule as the Android form ("Balance cannot be negative").
    opening_balance: Money = Field(default=Decimal("0.00"), ge=0, examples=["3700.00"])
    # Leave it out to use your default currency (GET /settings).
    currency: CurrencyCode | None = Field(default=None, examples=["USD"])


class AccountUpdate(CamelModel):
    """Body of PATCH /accounts/{id}. Only the fields sent are changed."""

    name: Name | None = None
    type: AccountType | None = None
    opening_balance: Money | None = Field(default=None, ge=0)
    currency: CurrencyCode | None = None


class AccountResponse(CamelModel):
    """
    An account with its LIVE balance (Phase 4):

        {"name": "Bank", "openingBalance": "3700.00",
         "income": "5200.00", "expenses": "1280.00", "balance": "7620.00", ...}

    `openingBalance` is STORED (what the user typed); `income`, `expenses` and
    `balance` are DERIVED from transactions every time (never stored).
    Android: AccountUiModel(startingBalance, calculatedBalance, income, expenses).
    """

    id: uuid.UUID
    name: str
    type: AccountType
    opening_balance: Decimal  # serialized as a string, e.g. "3700.00"
    income: Decimal  # sum of INCOME transactions in this account
    expenses: Decimal  # sum of EXPENSE transactions in this account
    balance: Decimal  # opening_balance + income - expenses
    currency: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_balance(cls, item: "AccountBalance") -> "AccountResponse":
        """
        Build the response from an AccountBalance (account + totals).
        The fields come from two objects, so they're copied one by one
        instead of using from_attributes.
        """
        account = item.account
        return cls(
            id=account.id,
            name=account.name,
            type=account.type,
            opening_balance=account.opening_balance,
            income=item.income,
            expenses=item.expenses,
            balance=item.balance,
            currency=account.currency,
            created_at=account.created_at,
            updated_at=account.updated_at,
        )
