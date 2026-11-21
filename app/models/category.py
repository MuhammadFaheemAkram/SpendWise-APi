"""
The `categories` table: labels like "Food" (EXPENSE) or "Salary" (INCOME).

Every transaction and budget will point to a category (Phases 3-4).
"""

from sqlalchemy import Enum, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import CategoryType


class Category(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "categories"

    __table_args__ = (
        # "Food" can exist once as EXPENSE. (In Phase 2 this becomes unique PER USER.)
        UniqueConstraint("name", "type"),
    )

    name: Mapped[str] = mapped_column(String(50))

    # Native PostgreSQL ENUM type named "category_type". The database itself
    # rejects any value other than INCOME / EXPENSE - a second line of defence
    # after Pydantic. (Trade-off: adding a value later needs a small migration,
    # `ALTER TYPE category_type ADD VALUE ...`.)
    type: Mapped[CategoryType] = mapped_column(Enum(CategoryType, name="category_type"))

    # Material icon name the Android app renders, e.g. "restaurant".
    icon_name: Mapped[str] = mapped_column(String(50))

    # "#2F855A" - 7 characters including the leading '#'.
    color_hex: Mapped[str] = mapped_column(String(7))

    # True for the starter categories created by the seed script.
    is_default: Mapped[bool] = mapped_column(default=False)

    def __repr__(self) -> str:
        return f"<Category {self.name!r} {self.type}>"
