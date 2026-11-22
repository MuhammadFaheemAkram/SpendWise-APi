"""
ReportService: the dashboard and the reports, for ONE user. Read-only (no commit).

It turns a month ("2026-11") into a time range in the USER'S time zone, asks
ReportRepository for the aggregates, and shapes the response. The arithmetic
left for Python is tiny: net = income - expense, and percentages.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.months import current_month, month_range, next_month, previous_month
from app.models import User
from app.repositories import BudgetRepository, CategoryTotal, ReportRepository
from app.schemas import (
    CategorySpending,
    DashboardResponse,
    MonthlyReportResponse,
    MonthTotals,
    TransactionResponse,
    TrendResponse,
)

RECENT_TRANSACTIONS = 5


class ReportService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user
        self.report_repository = ReportRepository(db)
        self.budget_repository = BudgetRepository(db)

    # ----------------------------------------------------------- endpoints

    def monthly_report(self, month: date | None, currency: str | None) -> MonthlyReportResponse:
        month = self._month_or_current(month)
        currency = currency or self.user.currency
        start, end = self._range(month)

        totals = self.report_repository.totals(self.user.id, currency, start, end)
        by_category = self._category_spending(currency, start, end, totals.expenses)
        highest = self.report_repository.highest_transaction(self.user.id, currency, start, end)

        top_category = None
        if len(by_category) > 0:
            top_category = by_category[0]  # already sorted, biggest first

        highest_response = None
        if highest is not None:
            highest_response = TransactionResponse.model_validate(highest)

        return MonthlyReportResponse(
            month=month,
            time_zone=self.user.time_zone,
            currency=currency,
            total_income=totals.income,
            total_expense=totals.expenses,
            net_balance=totals.income - totals.expenses,
            transaction_count=totals.transaction_count,
            spending_by_category=by_category,
            top_spending_category=top_category,
            highest_transaction=highest_response,
        )

    def dashboard(self, month: date | None, currency: str | None) -> DashboardResponse:
        month = self._month_or_current(month)
        currency = currency or self.user.currency
        start, end = self._range(month)

        totals = self.report_repository.totals(self.user.id, currency, start, end)
        by_category = self._category_spending(currency, start, end, totals.expenses)
        recent = self.report_repository.recent_transactions(
            self.user.id, currency, start, end, limit=RECENT_TRANSACTIONS
        )

        # Budgets: REUSE the Phase 4 query (one query for all budgets of the
        # month, each with its spent amount) and add up the ones in this currency.
        #
        # The Android app calculates "remaining = all budget limits - ALL expenses",
        # so spending in a category WITHOUT a budget (e.g. Health) eats into
        # the budget. Here only spending in budgeted categories counts.
        budget_limit = Decimal("0.00")
        budget_spent = Decimal("0.00")
        all_progress = self.budget_repository.list_progress(
            self.user.id, month, self.user.time_zone, self.user.budget_start_day
        )
        for progress in all_progress:
            if progress.budget.currency != currency:
                continue
            budget_limit = budget_limit + progress.budget.limit_amount
            budget_spent = budget_spent + progress.spent

        top_category_name = None
        if len(by_category) > 0:
            top_category_name = by_category[0].category_name

        recent_responses = []
        for transaction in recent:
            recent_responses.append(TransactionResponse.model_validate(transaction))

        return DashboardResponse(
            month=month,
            time_zone=self.user.time_zone,
            currency=currency,
            total_income=totals.income,
            total_expense=totals.expenses,
            net_balance=totals.income - totals.expenses,
            budget_limit=budget_limit,
            budget_spent=budget_spent,
            remaining_budget=budget_limit - budget_spent,
            top_category_name=top_category_name,
            spending_by_category=by_category,
            recent_transactions=recent_responses,
        )

    def trend(self, end_month: date | None, months: int, currency: str | None) -> TrendResponse:
        """
        Income and expenses for the last `months` months, oldest first.

        The query only returns months that HAVE transactions. A chart needs
        every month, so the gaps are filled with zeros here:

            database:  {Sep: ..., Nov: ...}
            response:  [Sep, Oct (all zeros), Nov]
        """
        last_month = self._month_or_current(end_month)
        currency = currency or self.user.currency

        first_month = last_month
        for _ in range(months - 1):
            first_month = previous_month(first_month)

        start, _ = self._range(first_month)
        _, end = self._range(last_month)
        buckets = self.report_repository.monthly_buckets(
            self.user.id, currency, self.user.time_zone, self.user.budget_start_day, start, end
        )

        # Index the database rows by month, then walk every month in order.
        bucket_by_month = {}
        for bucket in buckets:
            bucket_by_month[bucket.month] = bucket

        points = []
        month = first_month
        for _ in range(months):
            income = Decimal("0.00")
            expenses = Decimal("0.00")
            bucket = bucket_by_month.get(month)
            if bucket is not None:
                income = bucket.income
                expenses = bucket.expenses
            points.append(MonthTotals(month=month, income=income, expenses=expenses, net=income - expenses))
            month = next_month(month)

        return TrendResponse(time_zone=self.user.time_zone, currency=currency, months=points)

    # ------------------------------------------------------------- helpers

    def _month_or_current(self, month: date | None) -> date:
        """The requested month, or the current month IN THE USER'S TIME ZONE."""
        if month is None:
            return current_month(self.user.time_zone, self.user.budget_start_day)
        return month

    def _range(self, month: date):
        """[start, end) of the month (cycle), in the user's zone, from their start day."""
        return month_range(month, self.user.time_zone, self.user.budget_start_day)

    def _category_spending(self, currency, start, end, total_expense: Decimal) -> list[CategorySpending]:
        """Spending per category, with each one's share of the total (0.25 = 25 %)."""
        rows: list[CategoryTotal] = self.report_repository.spending_by_category(
            self.user.id, currency, start, end
        )
        results = []
        for row in rows:
            percentage = 0.0
            if total_expense > 0:
                percentage = round(float(row.amount / total_expense), 4)
            results.append(
                CategorySpending(
                    category_id=row.category_id,
                    category_name=row.category_name,
                    color_hex=row.color_hex,
                    amount=row.amount,
                    percentage=percentage,
                    transaction_count=row.transaction_count,
                )
            )
        return results
