"""
Transaction endpoints (all under /api/v1, all need `Authorization: Bearer <token>`):

    GET    /transactions          list: filters + search + sort + pagination
    POST   /transactions          create                         -> 201
    GET    /transactions/export.csv   all matching rows as a CSV file (Phase 7, streamed)
    GET    /transactions/{id}     one transaction
    PATCH  /transactions/{id}     partial update
    DELETE /transactions/{id}     delete                         -> 204

Android mapping (replaces in-memory filtering in FilterTransactionsUseCase etc.):
    "All time"     -> no dateFrom / dateTo
    "This month"   -> dateFrom = 1st of this month 00:00, dateTo = 1st of next month 00:00
    "Last 30 days" -> dateFrom = now - 30 days
    search box     -> ?search=...
    sort chips     -> ?sort=NEWEST | OLDEST | HIGHEST_AMOUNT | LOWEST_AMOUNT
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from fastapi.responses import StreamingResponse

from app.api.deps import ClockDep, TransactionServiceDep
from app.schemas import (
    TransactionCreate,
    TransactionFilters,
    TransactionListResponse,
    TransactionMatchFilters,
    TransactionResponse,
    TransactionUpdate,
)

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.get("", response_model=TransactionListResponse)
def list_transactions(
    service: TransactionServiceDep,
    # A Pydantic model filled from the QUERY STRING (not the body): every
    # field of TransactionFilters becomes one ?name=value parameter, with
    # its validation (dates need a time zone, limit 1-100, sort whitelist ...).
    filters: Annotated[TransactionFilters, Query()],
):
    """
    The logged-in user's transactions, one page at a time (newest first by default).
    Filters combine with AND. Date range is `[dateFrom, dateTo)`.
    """
    return service.list_transactions(filters)


@router.post("", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transaction(transaction_in: TransactionCreate, service: TransactionServiceDep):
    """
    Record an income or expense. **422** if the category/account isn't yours, or
    if the type doesn't match the category (e.g. an EXPENSE in "Salary").
    """
    return service.create_transaction(transaction_in)


# Must come BEFORE "/{transaction_id}": FastAPI tries routes in order, and
# "/{transaction_id}" would grab "export.csv" and answer 422 ("not a valid UUID").
@router.get(
    "/export.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}, "description": "A CSV file, streamed."}},
)
def export_transactions(
    filters: Annotated[TransactionMatchFilters, Query()],
    service: TransactionServiceDep,
    clock: ClockDep,
):
    """
    Download ALL matching transactions as CSV (same filters as the list, no
    paging), oldest first, dates in your time zone. Streamed: the file is
    sent while it's being built, so even a huge history uses little memory.

    The database session stays open until the last row is sent: in the
    FastAPI version used here (0.163), a `yield` dependency (get_db) closes
    AFTER a streaming response finishes. This has changed between FastAPI
    versions, so it was checked with an experiment (and a test covers the export).
    """
    today = clock.now().strftime("%Y-%m-%d")
    return StreamingResponse(
        service.export_csv(filters),
        media_type="text/csv; charset=utf-8",
        # attachment = "download this", with a suggested file name.
        headers={"Content-Disposition": f'attachment; filename="spendwise-transactions-{today}.csv"'},
    )


@router.get("/{transaction_id}", response_model=TransactionResponse)
def get_transaction(transaction_id: uuid.UUID, service: TransactionServiceDep):
    return service.get_transaction(transaction_id)


@router.patch("/{transaction_id}", response_model=TransactionResponse)
def update_transaction(transaction_id: uuid.UUID, transaction_in: TransactionUpdate, service: TransactionServiceDep):
    """Change any fields. `"note": null` clears the note. Same rules as create."""
    return service.update_transaction(transaction_id, transaction_in)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(transaction_id: uuid.UUID, service: TransactionServiceDep):
    service.delete_transaction(transaction_id)
