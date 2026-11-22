"""
Building blocks shared by all schemas.

NEW: reusable "annotated types". Instead of repeating the same Field(...) rules
and validators on every model, we name a type ONCE and reuse it:

    name: Name          # trimmed, 1-50 characters
    opening_balance: Money

`Annotated[BaseType, rule1, rule2]` = "a BaseType that must follow these rules".
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
)
from pydantic.alias_generators import to_camel

from app.core.months import check_time_zone, format_month_key, parse_month_key


class CamelModel(BaseModel):
    """
    Python uses snake_case (`icon_name`), JSON uses camelCase (`iconName`) - the
    same keys the Android DTOs use. Converted automatically in both directions.

      from_attributes=True  -> can be built straight from a SQLAlchemy object
      populate_by_name=True -> snake_case input also accepted (handy in tests)
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


# A required display name: spaces around it removed, then 1-50 characters left.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]

# A money amount with at most 2 decimals and at most 12 digits in total
# (matches the NUMERIC(12, 2) database column).
#
# JSON FORMAT: Pydantic sends Decimal as a STRING, e.g. "280.00", not 280.0.
# That is deliberate: a JSON number would be parsed into a float/Double on the
# client and lose exactness. Input may be either "12.50" or 12.5.
Money = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]

# "#2F855A"
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]

def normalize_code(value: object) -> object:
    """' eur ' -> 'EUR'. Non-strings are passed through for Pydantic to reject."""
    if isinstance(value, str):
        return value.strip().upper()
    return value


# ISO 4217 currency code, e.g. "USD".
# GOTCHA (found by a test): inside StringConstraints the `pattern` is checked
# against the ORIGINAL input, before strip/to_upper, so " eur " would fail.
# A BeforeValidator runs FIRST, so the pattern sees the cleaned "EUR".
CurrencyCode = Annotated[str, BeforeValidator(normalize_code), StringConstraints(pattern=r"^[A-Z]{3}$")]

# A money amount that must be greater than zero (transaction amounts, budget limits).
PositiveMoney = Annotated[Money, Field(gt=0)]


def to_month_start(value: object) -> object:
    """
    Accepts "2026-11" (from JSON or the URL) and returns date(2026, 11, 1).
    A `date` (e.g. read from the database) must already be a first day.
    Raising ValueError makes Pydantic answer 422 with our message.
    """
    if isinstance(value, str):
        return parse_month_key(value)
    if isinstance(value, date) and not isinstance(value, datetime):
        if value.day != 1:
            raise ValueError("A month must be the first day of the month")
        return value
    raise ValueError("Use the format YYYY-MM, for example 2026-11")


# A calendar month: "2026-11" in JSON, date(2026, 11, 1) in Python and PostgreSQL.
#   BeforeValidator  -> text to date on the way IN
#   PlainSerializer  -> date to text on the way OUT
#   WithJsonSchema   -> Swagger shows it as a "YYYY-MM" string, not a full date
#
# GOTCHA (found by a test): without when_used="json", model_dump() ALSO turned
# the month into the text "2026-12", and the service then compared a DATE
# column with a string ("operator does not exist: date = character varying").
# Now Python code always gets a `date`; only JSON output gets "2026-12".
MonthKey = Annotated[
    date,
    BeforeValidator(to_month_start),
    PlainSerializer(format_month_key, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^\d{4}-\d{2}$", "examples": ["2026-11"]}),
]


# An IANA time zone name: "Asia/Karachi", "Europe/London", "UTC".
# Android: TimeZone.getDefault().id gives exactly this kind of name.
# Fixed offsets like "+05:00" are NOT accepted: an offset can't know about
# daylight saving time, a zone name can.
TimeZoneName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    AfterValidator(check_time_zone),
]
