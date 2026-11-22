"""
Budget endpoints (all under /api/v1, all need login):

    GET    /budgets?month=2026-11   that month's budgets, most used first
    POST   /budgets                 create            -> 201
    GET    /budgets/{id}            one budget
    PATCH  /budgets/{id}            partial update
    DELETE /budgets/{id}            delete            -> 204

Every response includes LIVE numbers, calculated from transactions on each
request: spent, remaining, progress, isOverBudget.

Android mapping:
    BudgetsViewModel.selectedMonth      -> ?month=2026-11
    CalculateBudgetProgressUseCase      -> done by the server now
    BudgetDto.spentAmount (stored)      -> `spent` (calculated, read-only)
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import BudgetServiceDep
from app.schemas import BudgetCreate, BudgetFilters, BudgetResponse, BudgetUpdate

router = APIRouter(prefix="/budgets", tags=["Budgets"])


@router.get("", response_model=list[BudgetResponse])
def list_budgets(filters: Annotated[BudgetFilters, Query()], service: BudgetServiceDep):
    """Your budgets for one month (`?month=2026-11`), the most used first."""
    responses = []
    for item in service.list_budgets(filters.month):
        responses.append(BudgetResponse.from_progress(item))
    return responses


@router.post("", response_model=BudgetResponse, status_code=status.HTTP_201_CREATED)
def create_budget(budget_in: BudgetCreate, service: BudgetServiceDep):
    """
    Create a budget for one EXPENSE category in one month.

    **409** if that category already has a budget that month.
    **422** if the category isn't yours, isn't an expense category, or the limit isn't > 0.
    """
    return BudgetResponse.from_progress(service.create_budget(budget_in))


@router.get("/{budget_id}", response_model=BudgetResponse)
def get_budget(budget_id: uuid.UUID, service: BudgetServiceDep):
    return BudgetResponse.from_progress(service.get_budget(budget_id))


@router.patch("/{budget_id}", response_model=BudgetResponse)
def update_budget(budget_id: uuid.UUID, budget_in: BudgetUpdate, service: BudgetServiceDep):
    return BudgetResponse.from_progress(service.update_budget(budget_id, budget_in))


@router.delete("/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(budget_id: uuid.UUID, service: BudgetServiceDep):
    service.delete_budget(budget_id)
