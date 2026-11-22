"""
Request / response shapes for transactions.

Android DTO this replaces: TransactionDto(id, title, amount, currency, type,
categoryId, accountId, date, note, createdAt, updatedAt). Differences:
  - amount is an exact decimal STRING ("84.20"), not a Double
  - `occurredAt` is an ISO 8601 date-time WITH a time zone, not epoch millis
  - `currency` comes from the account (read-only)
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AwareDatetime, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

from app.models.enums import TransactionSort, TransactionType
from app.schemas.common import CamelModel, PositiveMoney


def blank_to_none(value: object) -> object:
    """'   ' -> None, so an empty note is stored as NULL, not as spaces."""
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


# Same rule as the Android form: at least 2 characters after trimming.
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]

# GOTCHA (found by a test): the string rules must be attached to `str` ONLY.
# Written as Annotated[str | None, StringConstraints(...)], Pydantic applies
# max_length to None as well and crashes with "Unable to apply constraint
# 'max_length' to supplied value None". So: (constrained str) | None.
NoteText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Note = Annotated[NoteText | None, BeforeValidator(blank_to_none)]

# Amounts use PositiveMoney from common.py (gt=0: "Amount must be greater
# than zero", the Android form's rule). Budgets reuse it for their limit.


class TransactionCreate(CamelModel):
    """Body of POST /transactions."""

    title: Title = Field(examples=["Grocery market"])
    amount: PositiveMoney = Field(examples=["84.20"])
    type: TransactionType = Field(examples=["EXPENSE"])
    category_id: uuid.UUID
    account_id: uuid.UUID
    # AwareDatetime = a date-time WITH a time zone, e.g. "2026-11-05T14:30:00+05:00".
    # A naive value like "2026-11-05T14:30:00" is rejected (422): without a
    # zone, the server can't know which moment the user meant. Leave it out
    # to use "now".
    occurred_at: AwareDatetime | None = Field(default=None, examples=["2026-11-05T14:30:00+05:00"])
    note: Note = None


class TransactionUpdate(CamelModel):
    """Body of PATCH /transactions/{id}. Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")  # reject typos like "ammount"

    title: Title | None = None
    amount: PositiveMoney | None = None
    type: TransactionType | None = None
    category_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    occurred_at: AwareDatetime | None = None
    note: Note = None


class TransactionResponse(CamelModel):
    id: uuid.UUID
    title: str
    amount: Decimal  # "84.20"
    type: TransactionType
    category_id: uuid.UUID
    account_id: uuid.UUID
    currency: str  # from the account
    occurred_at: datetime
    note: str | None
    # Phase 6: the recurring rule that created it (null when entered by hand,
    # or when that rule was deleted later).
    recurring_transaction_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class TransactionListResponse(CamelModel):
    """
    One page of results: {"items": [...], "total": 57, "limit": 20, "offset": 0}.
    `total` counts ALL matching transactions, so the app knows if more pages exist.
    """

    items: list[TransactionResponse]
    total: int
    limit: int
    offset: int


class TransactionMatchFilters(CamelModel):
    """
    WHICH transactions match (Phase 7 split this out of TransactionFilters).
    Shared by the paged list (GET /transactions) and the CSV export
    (GET /transactions/export.csv), so both always filter the same way.
    See TransactionFilters below for the full description.
    """

    type: TransactionType | None = None
    category_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    date_from: AwareDatetime | None = None
    date_to: AwareDatetime | None = None
    search: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)] = Field(
        default=None, description="Case-insensitive text search in title and note."
    )

    @model_validator(mode="after")
    def check_date_range(self) -> "TransactionMatchFilters":
        """A model validator sees ALL fields at once, so it can compare two of them."""
        if self.date_from is not None and self.date_to is not None and self.date_from >= self.date_to:
            raise ValueError("dateFrom must be earlier than dateTo")
        return self


class TransactionFilters(TransactionMatchFilters):
    """
    Query parameters of GET /transactions, collected in ONE validated model:

        /transactions?type=EXPENSE&categoryId=...&dateFrom=2026-11-01T00:00:00Z
                     &dateTo=2026-12-01T00:00:00Z&search=coffee&sort=NEWEST&limit=20&offset=0

    FastAPI fills it from the URL when the endpoint declares
    `filters: Annotated[TransactionFilters, Query()]`. Names are camelCase,
    like the JSON. Every filter is optional; they combine with AND.

    DATE RANGE = half-open interval [dateFrom, dateTo):
        dateFrom is INCLUDED, dateTo is EXCLUDED.
    "November" is dateFrom=Nov 1 00:00, dateTo=Dec 1 00:00, with no gaps or
    overlaps between months and no "23:59:59.999" tricks. Remember to
    URL-encode a "+" in an offset as %2B (or use "Z" for UTC).

    The matching fields (type ... search) and the date check are inherited
    from TransactionMatchFilters; this class adds HOW to page through them.
    """

    sort: TransactionSort = TransactionSort.NEWEST
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
