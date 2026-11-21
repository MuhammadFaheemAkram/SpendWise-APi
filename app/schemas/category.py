"""
Request / response shapes for categories.

Android DTO this matches: CategoryDto(id, name, type, iconName, colorHex, isDefault).
"""

import uuid
from datetime import datetime

from pydantic import ConfigDict, Field

from app.models.enums import CategoryType
from app.schemas.common import CamelModel, HexColor, Name


class CategoryCreate(CamelModel):
    """Body of POST /categories."""

    name: Name = Field(examples=["Groceries"])
    type: CategoryType = Field(examples=["EXPENSE"])
    icon_name: Name = Field(default="category", examples=["shopping_cart"])
    color_hex: HexColor = Field(default="#718096", examples=["#2F855A"])


class CategoryUpdate(CamelModel):
    """
    Body of PATCH /categories/{id}. Only the fields sent are changed.

    `type` is deliberately NOT editable: from Phase 3 every transaction must
    match its category's type (an EXPENSE can't use "Salary"). Flipping a
    category from EXPENSE to INCOME would silently break all its transactions.

    extra="forbid": unknown fields (like "type") are REJECTED with 422 instead of
    being silently ignored, so the client learns the field can't be changed.
    (A child model's model_config is merged with CamelModel's config.)
    """

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    icon_name: Name | None = None
    color_hex: HexColor | None = None


class CategoryResponse(CamelModel):
    id: uuid.UUID
    name: str
    type: CategoryType
    icon_name: str
    color_hex: str
    is_default: bool
    created_at: datetime
    updated_at: datetime
