"""
The `categories` table: labels like "Food" (EXPENSE) or "Salary" (INCOME).

Every transaction and budget will point to a category (Phases 3-4).
"""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import CategoryType

if TYPE_CHECKING:
    from app.models.user import User


class Category(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "categories"

    __table_args__ = (
        # Each user can have "Food" once as EXPENSE. Two different users can
        # both have "Food" - uniqueness is PER USER, so user_id is part of it.
        UniqueConstraint("user_id", "name", "type"),
    )

    # Owner. ondelete="CASCADE": deleting a user deletes their categories.
    # index=True: almost every query is "WHERE user_id = ?", so index it.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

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

    # True for the starter categories every new user gets at registration.
    is_default: Mapped[bool] = mapped_column(default=False)

    user: Mapped["User"] = relationship(back_populates="categories", lazy="raise")

    def __repr__(self) -> str:
        return f"<Category {self.name!r} {self.type}>"
