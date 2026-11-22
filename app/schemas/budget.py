"""
Request / response shapes for budgets.

Android DTO this replaces: BudgetDto(id, categoryId, month, limitAmount,
spentAmount, currency). Differences:
  - money is an exact decimal STRING ("600.00"), not a Double
  - `spent`, `remaining`, `progress` and `isOverBudget` are calculated by the
    server on every read (read-only); the app no longer stores `spentAmount`
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from pydantic import ConfigDict, Field

from app.schemas.common import CamelModel, CurrencyCode, MonthKey, PositiveMoney

# Type-checking only, to avoid a circular import (see schemas/account.py).
if TYPE_CHECKING:
    from app.repositories import BudgetProgress


class BudgetCreate(CamelModel):
    """Body of POST /budgets."""

    category_id: uuid.UUID
    month: MonthKey = Field(examples=["2026-11"])
    # Same rule as the Android form: "Budget must be greater than zero".
    limit_amount: PositiveMoney = Field(examples=["600.00"])
    # Leave it out to use your default currency (GET /settings).
    currency: CurrencyCode | None = Field(default=None, examples=["USD"])


class BudgetUpdate(CamelModel):
    """Body of PATCH /budgets/{id}. Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")  # reject typos and read-only fields like "spent"

    category_id: uuid.UUID | None = None
    month: MonthKey | None = None
    limit_amount: PositiveMoney | None = None
    currency: CurrencyCode | None = None


class BudgetResponse(CamelModel):
    """
    {"categoryId": "...", "month": "2026-11", "limitAmount": "600.00",
     "spent": "84.20", "remaining": "515.80", "progress": 0.1403,
     "isOverBudget": false, "currency": "USD", ...}
    """

    id: uuid.UUID
    category_id: uuid.UUID
    month: MonthKey
    limit_amount: Decimal
    currency: str
    spent: Decimal  # this month's EXPENSE transactions in this category (same currency)
    remaining: Decimal  # limit - spent (negative when over budget)
    progress: float  # spent / limit: 0.25 = 25 % used, 1.10 = 10 % over
    is_over_budget: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_progress(cls, item: "BudgetProgress") -> "BudgetResponse":
        """Copy the stored fields from the budget and the derived ones from the progress."""
        budget = item.budget
        return cls(
            id=budget.id,
            category_id=budget.category_id,
            month=budget.month,
            limit_amount=budget.limit_amount,
            currency=budget.currency,
            spent=item.spent,
            remaining=item.remaining,
            progress=item.progress,
            is_over_budget=item.is_over_budget,
            created_at=budget.created_at,
            updated_at=budget.updated_at,
        )


class BudgetFilters(CamelModel):
    """
    Query parameters of GET /budgets:  /budgets?month=2026-11

    `month` is REQUIRED. The Android Budgets screen always shows one month
    (with previous / next buttons), so the app always knows which one it wants.
    """

    month: MonthKey = Field(description="The month to show, as YYYY-MM.", examples=["2026-11"])

