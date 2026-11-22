"""
Response shapes for the dashboard and reports (Phase 5). All read-only.

Android models these replace (all calculated on the phone today):
    DashboardSummary  -> DashboardResponse
    MonthlyReport     -> MonthlyReportResponse
    CategorySpending  -> CategorySpending

Every report is for ONE currency (default: the user's currency setting) and uses the user's time zone
to decide where a month starts. Both are echoed back in the response, so the
app can show exactly what was calculated.
"""

import uuid
from decimal import Decimal

from pydantic import Field

from app.schemas.common import CamelModel, CurrencyCode, MonthKey
from app.schemas.transaction import TransactionResponse


class CategorySpending(CamelModel):
    """One slice of the spending pie chart."""

    category_id: uuid.UUID
    category_name: str
    color_hex: str
    amount: Decimal
    percentage: float  # share of the month's expenses: 0.25 = 25 % (Android: percentage)
    transaction_count: int


class MonthlyReportResponse(CamelModel):
    """GET /reports/monthly (Android: Reports screen)."""

    month: MonthKey
    time_zone: str
    currency: str
    total_income: Decimal
    total_expense: Decimal
    net_balance: Decimal  # income - expense (negative = spent more than earned)
    transaction_count: int
    spending_by_category: list[CategorySpending]  # biggest first
    top_spending_category: CategorySpending | None  # None when nothing was spent
    highest_transaction: TransactionResponse | None


class DashboardResponse(CamelModel):
    """GET /dashboard (Android: Dashboard screen), everything in ONE request."""

    month: MonthKey
    time_zone: str
    currency: str
    total_income: Decimal
    total_expense: Decimal
    net_balance: Decimal  # Android DashboardSummary.balance
    budget_limit: Decimal  # sum of this month's budget limits
    budget_spent: Decimal  # spending in the BUDGETED categories only
    remaining_budget: Decimal  # budget_limit - budget_spent
    top_category_name: str | None
    spending_by_category: list[CategorySpending]
    recent_transactions: list[TransactionResponse]  # latest 5 of the month


class MonthTotals(CamelModel):
    """One point of the income-vs-expense trend chart."""

    month: MonthKey
    income: Decimal
    expenses: Decimal
    net: Decimal


class TrendResponse(CamelModel):
    """GET /reports/trend: the last N months, oldest first, with no gaps."""

    time_zone: str
    currency: str
    months: list[MonthTotals]


class ReportFilters(CamelModel):
    """
    Query parameters of GET /dashboard and GET /reports/monthly:

        ?month=2026-11&currency=USD

    `month` is optional: without it, the CURRENT month in the user's time
    zone is used (at 23:30 UTC on Nov 30, that's already December in Karachi).
    """

    month: MonthKey | None = Field(default=None, description="YYYY-MM; default: this month in your time zone.")
    currency: CurrencyCode | None = Field(
        default=None, description="Only accounts in this currency are counted. Default: your currency setting."
    )


class TrendFilters(CamelModel):
    """Query parameters of GET /reports/trend:  ?months=6&endMonth=2026-11&currency=USD"""

    end_month: MonthKey | None = Field(default=None, description="Last month shown; default: this month.")
    months: int = Field(default=6, ge=1, le=24, description="How many months, 1-24.")
    currency: CurrencyCode | None = Field(default=None, description="Default: your currency setting.")
