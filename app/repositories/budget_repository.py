"""
BudgetRepository: every database query for the `budgets` table.
Every read is filtered by user_id, like the other repositories.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.months import month_range
from app.models import Account, Budget, Transaction, TransactionType

ZERO = Decimal("0.00")


@dataclass
class BudgetProgress:
    """
    One budget plus how much of it was spent (Android: BudgetProgress).
    `spent` comes from the database; the rest is simple arithmetic on it.
    """

    budget: Budget
    spent: Decimal

    @property
    def remaining(self) -> Decimal:
        """Negative when over budget: -50.00 means 50 over."""
        return self.budget.limit_amount - self.spent

    @property
    def progress(self) -> float:
        """
        spent / limit: 0.5 = half used, 1.0 = all used, 1.2 = 20% over.
        A float is fine here: it's a RATIO for a progress bar, not money.
        """
        ratio = self.spent / self.budget.limit_amount  # limit > 0 (CHECK constraint)
        return round(float(ratio), 4)

    @property
    def is_over_budget(self) -> bool:
        return self.spent > self.budget.limit_amount


class BudgetRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_progress(
        self,
        user_id: uuid.UUID,
        month: date,
        time_zone: str,
        start_day: int = 1,
        budget_id: uuid.UUID | None = None,
    ) -> list[BudgetProgress]:
        """
        The user's budgets for one month, each with its `spent` amount, in ONE query.

        Step 1 - a SUBQUERY adds up this month's expenses per category and currency:

            SELECT t.category_id, a.currency, SUM(t.amount) AS spent
            FROM transactions t JOIN accounts a ON a.id = t.account_id
            WHERE t.user_id = ? AND t.type = 'EXPENSE'
              AND t.occurred_at >= <Nov 1 00:00 in the user's zone> AND t.occurred_at < <Dec 1 00:00 ...>
            GROUP BY t.category_id, a.currency

        Step 2 - LEFT JOIN the budgets to those sums:

            SELECT budgets.*, COALESCE(s.spent, 0.00)
            FROM budgets LEFT OUTER JOIN (step 1) s
              ON s.category_id = budgets.category_id AND s.currency = budgets.currency
            WHERE budgets.user_id = ? AND budgets.month = '2026-11-01'
            ORDER BY COALESCE(s.spent, 0.00) / budgets.limit_amount DESC, budgets.id

        Why this shape:
          - Summing in a subquery FIRST gives one row per category; joining
            budgets to raw transactions and then grouping would also work, but
            this reads more like the question: "how much per category?"
          - LEFT JOIN keeps budgets with no spending yet (spent = 0.00).
          - Joining accounts gives each transaction's currency, so a USD
            budget only counts USD spending.
          - ORDER BY progress, most used first: the same order as the Android
            app (sortedByDescending { it.progress }). `id` breaks ties.

        Android equivalent: CalculateBudgetProgressUseCase loads every
        transaction and filters them in Kotlin for every budget.
        """
        # Phase 5: the month starts at midnight where the USER lives, not in UTC.
        # Phase 7: ... and on the user's budget start day (1 = calendar month).
        start, end = month_range(month, time_zone, start_day)

        spent_per_category = (
            select(
                Transaction.category_id,
                Account.currency,
                func.sum(Transaction.amount).label("spent"),
            )
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.user_id == user_id,
                Transaction.type == TransactionType.EXPENSE,
                Transaction.occurred_at >= start,
                Transaction.occurred_at < end,
            )
            .group_by(Transaction.category_id, Account.currency)
            .subquery("spent_per_category")
        )

        spent = func.coalesce(spent_per_category.c.spent, ZERO)

        statement = (
            select(Budget, spent)
            .outerjoin(
                spent_per_category,
                and_(
                    spent_per_category.c.category_id == Budget.category_id,
                    spent_per_category.c.currency == Budget.currency,
                ),
            )
            .where(Budget.user_id == user_id, Budget.month == month)
            .order_by((spent / Budget.limit_amount).desc(), Budget.id)
        )
        if budget_id is not None:
            statement = statement.where(Budget.id == budget_id)

        results = []
        for budget, spent_amount in self.db.execute(statement).all():
            results.append(BudgetProgress(budget=budget, spent=spent_amount))
        return results

    def get_by_id(self, user_id: uuid.UUID, budget_id: uuid.UUID) -> Budget | None:
        """One budget, but only if it belongs to this user (otherwise None)."""
        statement = select(Budget).where(Budget.id == budget_id, Budget.user_id == user_id)
        return self.db.scalars(statement).first()

    def find(self, user_id: uuid.UUID, category_id: uuid.UUID, month: date) -> Budget | None:
        """The budget for this category in this month, if there is one."""
        statement = select(Budget).where(
            Budget.user_id == user_id,
            Budget.category_id == category_id,
            Budget.month == month,
        )
        return self.db.scalars(statement).first()

    def add(self, budget: Budget) -> Budget:
        self.db.add(budget)
        self.db.flush()
        return budget

    def delete(self, budget: Budget) -> None:
        self.db.delete(budget)
