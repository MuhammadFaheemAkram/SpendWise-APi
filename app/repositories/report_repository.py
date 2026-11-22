"""
ReportRepository: the read-only AGGREGATE queries behind the dashboard and reports.

ONE QUERY INSTEAD OF N
----------------------
The Android app loads EVERY transaction into memory, then filters and sums
them in Kotlin, once per screen. Here, PostgreSQL does the adding up and only
the results leave the database:

    totals for a month        -> 1 query, 1 row
    spending per category     -> 1 query, 1 row per category (GROUP BY)
    6-month income/expense    -> 1 query, 1 row per month    (GROUP BY month)

The "N+1" alternative, one SUM query per category or per month, would make
8 or 6 round trips to the database where 1 is enough.

Every query here applies the same filters:
    this user · accounts in ONE currency · occurred_at in [start, end)
(Currencies are never added together; see LEARNING_NOTES "Multi-Currency Rule".)
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.models import Account, Category, Transaction, TransactionType

ZERO = Decimal("0.00")


@dataclass
class Totals:
    income: Decimal
    expenses: Decimal
    transaction_count: int


@dataclass
class CategoryTotal:
    category_id: uuid.UUID
    category_name: str
    color_hex: str
    amount: Decimal
    transaction_count: int


@dataclass
class MonthBucket:
    month: date  # first day of the month, in the user's time zone
    income: Decimal
    expenses: Decimal


class ReportRepository:
    def __init__(self, db: Session):
        self.db = db

    def _conditions(
        self, user_id: uuid.UUID, currency: str, start: datetime, end: datetime
    ) -> list[ColumnElement[bool]]:
        """The WHERE conditions every report shares (needs a JOIN to accounts)."""
        return [
            Transaction.user_id == user_id,
            Account.currency == currency,
            Transaction.occurred_at >= start,
            Transaction.occurred_at < end,
        ]

    def totals(self, user_id: uuid.UUID, currency: str, start: datetime, end: datetime) -> Totals:
        """
        Income, expenses and the number of transactions, in ONE row:

            SELECT COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'INCOME'),  0.00),
                   COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'EXPENSE'), 0.00),
                   COUNT(t.id)
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE <shared conditions>
        """
        income = func.coalesce(
            func.sum(Transaction.amount).filter(Transaction.type == TransactionType.INCOME), ZERO
        )
        expenses = func.coalesce(
            func.sum(Transaction.amount).filter(Transaction.type == TransactionType.EXPENSE), ZERO
        )
        statement = (
            select(income, expenses, func.count(Transaction.id))
            .select_from(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .where(*self._conditions(user_id, currency, start, end))
        )
        row = self.db.execute(statement).one()  # an aggregate without GROUP BY: always exactly 1 row
        return Totals(income=row[0], expenses=row[1], transaction_count=row[2])

    def spending_by_category(
        self, user_id: uuid.UUID, currency: str, start: datetime, end: datetime
    ) -> list[CategoryTotal]:
        """
        Expenses per category, biggest first:

            SELECT c.id, c.name, c.color_hex, SUM(t.amount) AS amount, COUNT(t.id)
            FROM transactions t
            JOIN accounts a   ON a.id = t.account_id
            JOIN categories c ON c.id = t.category_id
            WHERE <shared conditions> AND t.type = 'EXPENSE'
            GROUP BY c.id
            ORDER BY amount DESC, c.name

        GROUP BY c.id turns "all matching transactions" into "one row per
        category". Plain JOINs (not LEFT JOINs) on purpose: a category with
        no spending this month doesn't belong in a pie chart.
        """
        amount = func.sum(Transaction.amount).label("amount")
        statement = (
            select(Category.id, Category.name, Category.color_hex, amount, func.count(Transaction.id))
            .select_from(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .join(Category, Category.id == Transaction.category_id)
            .where(*self._conditions(user_id, currency, start, end))
            .where(Transaction.type == TransactionType.EXPENSE)
            .group_by(Category.id)
            .order_by(amount.desc(), Category.name)
        )

        results = []
        for category_id, name, color_hex, total, count in self.db.execute(statement).all():
            results.append(
                CategoryTotal(
                    category_id=category_id,
                    category_name=name,
                    color_hex=color_hex,
                    amount=total,
                    transaction_count=count,
                )
            )
        return results

    def highest_transaction(
        self, user_id: uuid.UUID, currency: str, start: datetime, end: datetime
    ) -> Transaction | None:
        """The single largest transaction (income or expense, like the Android report)."""
        statement = (
            select(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .where(*self._conditions(user_id, currency, start, end))
            .order_by(Transaction.amount.desc(), Transaction.occurred_at.desc(), Transaction.id.desc())
            .limit(1)
        )
        return self.db.scalars(statement).first()

    def recent_transactions(
        self, user_id: uuid.UUID, currency: str, start: datetime, end: datetime, limit: int
    ) -> list[Transaction]:
        """The latest `limit` transactions of the period (dashboard list)."""
        statement = (
            select(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .where(*self._conditions(user_id, currency, start, end))
            .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
            .limit(limit)
        )
        return list(self.db.scalars(statement).all())

    def monthly_buckets(
        self,
        user_id: uuid.UUID,
        currency: str,
        time_zone: str,
        start_day: int,
        start: datetime,
        end: datetime,
    ) -> list[MonthBucket]:
        """
        Income and expenses PER MONTH, in the user's time zone, in ONE query:

            SELECT date_trunc('month', timezone('Asia/Karachi', t.occurred_at)) AS month,
                   COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'INCOME'),  0.00),
                   COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'EXPENSE'), 0.00)
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE <shared conditions>
            GROUP BY month
            ORDER BY month

        GROUP BY a CALCULATED value: every transaction gets the first day of
        its month, and rows with the same month are summed together.

        WHY timezone(...) FIRST: date_trunc('month', occurred_at) on its own
        cuts months in the CONNECTION's time zone, which is UTC (Phase 3).
        A Karachi purchase at 01:00 on Dec 1 is 20:00 UTC on Nov 30, so it
        would land in November. timezone('Asia/Karachi', occurred_at) first
        turns the moment into Karachi wall-clock time (Dec 1 01:00), and
        THEN date_trunc gives December. (Same as `occurred_at AT TIME ZONE 'Asia/Karachi'`.)

        BUDGET START DAY (Phase 7): with start day 25, the cycle "2026-11" is
        Nov 25 - Dec 24. Shift every local time BACK by 24 days before
        date_trunc: Nov 25 -> Nov 1 (November), Nov 24 -> Oct 31 (October).
        The same trick as current_month() in app/core/months.py:

            date_trunc('month', timezone(zone, occurred_at) - make_interval(days => start_day - 1))

        Months with no transactions are simply missing here; the service
        fills them in with zeros.
        """
        local_time = func.timezone(time_zone, Transaction.occurred_at)
        shifted = local_time - func.make_interval(0, 0, 0, start_day - 1)  # (years, months, weeks, days)
        local_month = func.date_trunc("month", shifted)
        income = func.coalesce(
            func.sum(Transaction.amount).filter(Transaction.type == TransactionType.INCOME), ZERO
        )
        expenses = func.coalesce(
            func.sum(Transaction.amount).filter(Transaction.type == TransactionType.EXPENSE), ZERO
        )
        statement = (
            select(local_month, income, expenses)
            .select_from(Transaction)
            .join(Account, Account.id == Transaction.account_id)
            .where(*self._conditions(user_id, currency, start, end))
            .group_by(local_month)
            .order_by(local_month)
        )

        buckets = []
        for month_start, month_income, month_expenses in self.db.execute(statement).all():
            # date_trunc returns a timestamp (e.g. 2026-11-01 00:00) -> keep the date part.
            buckets.append(MonthBucket(month=month_start.date(), income=month_income, expenses=month_expenses))
        return buckets
