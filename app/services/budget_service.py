"""
BudgetService: business rules for budgets. Created for ONE user.

Rules:
  1. The category must exist AND belong to the user           -> 422
  2. The category must be an EXPENSE category                  -> 422
     (a budget limits SPENDING; "Salary" can't have one. The Android
     form only offers expense categories, but the API must check too:
     any client can send any id.)
  3. One budget per category per month                         -> 409
     Checked here for a friendly message; the UNIQUE constraint is the
     safety net if two requests race (IntegrityError handler -> 409).
  4. Another user's budget, or an unknown id                   -> 404

Every method returns a BudgetProgress (budget + spent), so every response
shows live numbers.
"""

import uuid
from datetime import date

from sqlalchemy.orm import Session

from app.core.exceptions import BusinessRuleError, ConflictError, NotFoundError
from app.core.months import format_month_key
from app.models import Budget, Category, CategoryType, User
from app.repositories import BudgetProgress, BudgetRepository, CategoryRepository
from app.schemas import BudgetCreate, BudgetUpdate


class BudgetService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user
        self.budget_repository = BudgetRepository(db)
        self.category_repository = CategoryRepository(db)

    # ------------------------------------------------------------------ READ

    def list_budgets(self, month: date) -> list[BudgetProgress]:
        return self.budget_repository.list_progress(
            self.user.id, month, self.user.time_zone, self.user.budget_start_day
        )

    def get_budget(self, budget_id: uuid.UUID) -> BudgetProgress:
        budget = self._get_own_budget(budget_id)
        # The same query as the list, narrowed to this one budget.
        found = self.budget_repository.list_progress(
            self.user.id, budget.month, self.user.time_zone, self.user.budget_start_day, budget_id=budget.id
        )
        return found[0]

    # ----------------------------------------------------------------- WRITE

    def create_budget(self, data: BudgetCreate) -> BudgetProgress:
        category = self._get_own_expense_category(data.category_id)
        self._ensure_no_budget_yet(category, data.month)

        budget = Budget(
            user_id=self.user.id,
            category_id=category.id,
            month=data.month,
            limit_amount=data.limit_amount,
            currency=data.currency or self.user.currency,  # default: the user's setting
        )
        self.budget_repository.add(budget)
        self.db.commit()
        self.db.refresh(budget)  # load stored values (see update_budget for why)
        # Not "spent = 0": transactions from this month may already exist.
        return self.get_budget(budget.id)

    def update_budget(self, budget_id: uuid.UUID, data: BudgetUpdate) -> BudgetProgress:
        budget = self._get_own_budget(budget_id)
        changes = data.model_dump(exclude_unset=True)

        # Work out the FINAL category and month (changed or not), like
        # TransactionService.update does for category and type.
        new_category_id = changes.get("category_id") or budget.category_id
        new_month = changes.get("month") or budget.month

        if new_category_id != budget.category_id:
            self._get_own_expense_category(new_category_id)

        if new_category_id != budget.category_id or new_month != budget.month:
            category = self.category_repository.get_by_id(self.user.id, new_category_id)
            self._ensure_no_budget_yet(category, new_month)

        for field_name, new_value in changes.items():
            if new_value is None:
                continue  # every budget field is required: an explicit null is ignored
            setattr(budget, field_name, new_value)

        self.db.commit()
        # REFRESH = re-read the row from PostgreSQL. Why it's needed (found by a test):
        # the session keeps ONE Python object per row (the "identity map"). The
        # query in get_budget() finds this same object and hands it back as it
        # is: still holding Decimal("200") exactly as the client sent it, instead
        # of the stored NUMERIC(12,2) value 200.00, so the JSON said "200" instead
        # of "200.00". refresh() loads the real stored values (and the new updated_at).
        self.db.refresh(budget)
        return self.get_budget(budget.id)

    def delete_budget(self, budget_id: uuid.UUID) -> None:
        budget = self._get_own_budget(budget_id)
        self.budget_repository.delete(budget)
        self.db.commit()

    # --------------------------------------------------------------- helpers

    def _get_own_budget(self, budget_id: uuid.UUID) -> Budget:
        budget = self.budget_repository.get_by_id(self.user.id, budget_id)
        if budget is None:
            raise NotFoundError(f"Budget {budget_id} was not found.")
        return budget

    def _get_own_expense_category(self, category_id: uuid.UUID) -> Category:
        category = self.category_repository.get_by_id(self.user.id, category_id)
        if category is None:
            raise BusinessRuleError(f"Category {category_id} was not found.")
        if category.type != CategoryType.EXPENSE:
            raise BusinessRuleError(
                f"Budgets are for spending: '{category.name}' is an {category.type} category."
            )
        return category

    def _ensure_no_budget_yet(self, category: Category, month: date) -> None:
        existing = self.budget_repository.find(self.user.id, category.id, month)
        if existing is not None:
            raise ConflictError(
                f"You already have a budget for '{category.name}' in {format_month_key(month)}."
            )
