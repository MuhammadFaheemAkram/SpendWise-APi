"""
Request / response shapes for accounts.

Android DTO this matches: AccountDto(id, name, type, balanceAmount, currency).
We call the field `openingBalance` because that is what it really is: the
CURRENT balance will be calculated from transactions in Phase 4.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.models.enums import AccountType
from app.schemas.common import CamelModel, CurrencyCode, Money, Name


class AccountCreate(CamelModel):
    """Body of POST /accounts."""

    name: Name = Field(examples=["Bank"])
    type: AccountType = Field(examples=["BANK"])
    # ge=0: same rule as the Android form ("Balance cannot be negative").
    opening_balance: Money = Field(default=Decimal("0.00"), ge=0, examples=["3700.00"])
    currency: CurrencyCode = Field(default="USD", examples=["USD"])


class AccountUpdate(CamelModel):
    """Body of PATCH /accounts/{id}. Only the fields sent are changed."""

    name: Name | None = None
    type: AccountType | None = None
    opening_balance: Money | None = Field(default=None, ge=0)
    currency: CurrencyCode | None = None


class AccountResponse(CamelModel):
    id: uuid.UUID
    name: str
    type: AccountType
    opening_balance: Decimal  # serialized as a string, e.g. "3700.00"
    currency: str
    created_at: datetime
    updated_at: datetime
