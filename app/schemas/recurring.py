"""
Request / response shapes for recurring transactions (Phase 6).

Android DTO this replaces: RecurringTransactionDto(id, title, amount, currency,
type, categoryId, accountId, frequency, nextRunDate, note, isEnabled, ...).
Differences:
  - money is an exact decimal STRING, not a Double
  - dates are calendar DATES ("2026-12-01"), not epoch millis: "rent on the
    1st" is a day in the user's calendar, not a moment in time
  - `startDate` (the anchor) is new; `nextRunDate` and `runCount` are read-only
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import ConfigDict, Field

from app.models.enums import RecurrenceFrequency, TransactionType
from app.schemas.common import CamelModel, PositiveMoney
from app.schemas.transaction import Note, Title


class RecurringCreate(CamelModel):
    """Body of POST /recurring-transactions."""

    title: Title = Field(examples=["Apartment rent"])
    amount: PositiveMoney = Field(examples=["1200.00"])
    type: TransactionType = Field(examples=["EXPENSE"])
    category_id: uuid.UUID
    account_id: uuid.UUID
    frequency: RecurrenceFrequency = Field(examples=["MONTHLY"])
    # The first occurrence, in the user's calendar. Leave it out for "today".
    # Up to 1 year in the past is allowed: missed occurrences are created
    # straight away ("I've paid this rent since November").
    start_date: date | None = Field(default=None, examples=["2026-12-01"])
    note: Note = None
    is_enabled: bool = True


class RecurringUpdate(CamelModel):
    """
    Body of PATCH /recurring-transactions/{id}. Only the fields sent are changed.

    Schedule changes never re-create the past:
      - new `frequency`: the schedule continues from the next pending date
      - new `startDate`: must be today or later; the schedule restarts there
      - `isEnabled` false -> true: occurrences missed while paused are SKIPPED
    """

    model_config = ConfigDict(extra="forbid")  # nextRunDate / runCount are read-only

    title: Title | None = None
    amount: PositiveMoney | None = None
    type: TransactionType | None = None
    category_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    frequency: RecurrenceFrequency | None = None
    start_date: date | None = None
    note: Note = None
    is_enabled: bool | None = None


class RecurringResponse(CamelModel):
    id: uuid.UUID
    title: str
    amount: Decimal
    type: TransactionType
    category_id: uuid.UUID
    account_id: uuid.UUID
    currency: str  # from the account
    frequency: RecurrenceFrequency
    start_date: date
    next_run_date: date  # when the next transaction will be created
    run_count: int  # how many transactions it has created so far
    note: str | None
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


class RunResultResponse(CamelModel):
    """Result of POST /recurring-transactions/run (and of each scheduler run)."""

    rules_processed: int
    transactions_created: int
