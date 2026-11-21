"""
Building blocks shared by all schemas.

NEW: reusable "annotated types". Instead of repeating the same Field(...) rules
and validators on every model, we name a type ONCE and reuse it:

    name: Name          # trimmed, 1-50 characters
    opening_balance: Money

`Annotated[BaseType, rule1, rule2]` = "a BaseType that must follow these rules".
"""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel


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
