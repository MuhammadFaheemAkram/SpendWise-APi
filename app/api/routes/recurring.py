"""
Recurring transaction endpoints (all under /api/v1, all need login):

    GET    /recurring-transactions           list, next to run first
    POST   /recurring-transactions           create -> 201 (past-due occurrences are created at once)
    POST   /recurring-transactions/run       create everything due for you NOW ("sync now")
    GET    /recurring-transactions/{id}      one rule
    PATCH  /recurring-transactions/{id}      partial update (see RecurringUpdate for schedule rules)
    DELETE /recurring-transactions/{id}      delete the rule -> 204 (its transactions are kept)

The transactions themselves are created by a background job every hour
(app/core/scheduler.py). /run is for the app's pull-to-refresh, and for
trying it out in Swagger without waiting.

Android mapping:
    RecurringReminderWorker (does nothing today)  -> the server's scheduler
    RecurrenceFrequency.WEEKLY / MONTHLY          -> same names (+ YEARLY)
    nextRunDate (epoch millis)                    -> nextRunDate ("2026-12-01")
"""

import uuid

from fastapi import APIRouter, status

from app.api.deps import RecurringServiceDep
from app.schemas import RecurringCreate, RecurringResponse, RecurringUpdate, RunResultResponse

router = APIRouter(prefix="/recurring-transactions", tags=["Recurring transactions"])


@router.get("", response_model=list[RecurringResponse])
def list_recurring(service: RecurringServiceDep):
    return service.list_recurring()


@router.post("", response_model=RecurringResponse, status_code=status.HTTP_201_CREATED)
def create_recurring(recurring_in: RecurringCreate, service: RecurringServiceDep):
    """
    Create a rule. If `startDate` is today or earlier, the due transactions
    are created immediately. **422** for a category/account that isn't yours,
    a type that doesn't match the category, or a start date over 1 year ago.
    """
    return service.create_recurring(recurring_in)


# Declared BEFORE "/{recurring_id}" routes. (Different method here, but keeping
# fixed paths above parameter paths avoids "run" ever being read as an id.)
@router.post("/run", response_model=RunResultResponse)
def run_due(service: RecurringServiceDep):
    """Create all of YOUR transactions that are due now. Safe to call repeatedly."""
    result = service.run_due()
    return RunResultResponse(
        rules_processed=result.rules_processed,
        transactions_created=result.transactions_created,
    )


@router.get("/{recurring_id}", response_model=RecurringResponse)
def get_recurring(recurring_id: uuid.UUID, service: RecurringServiceDep):
    return service.get_recurring(recurring_id)


@router.patch("/{recurring_id}", response_model=RecurringResponse)
def update_recurring(recurring_id: uuid.UUID, recurring_in: RecurringUpdate, service: RecurringServiceDep):
    return service.update_recurring(recurring_id, recurring_in)


@router.delete("/{recurring_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring(recurring_id: uuid.UUID, service: RecurringServiceDep):
    service.delete_recurring(recurring_id)
