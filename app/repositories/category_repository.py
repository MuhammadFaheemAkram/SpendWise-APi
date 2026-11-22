"""
CategoryRepository: every database query for the `categories` table.

PHASE 2 - OWNERSHIP: every read takes a `user_id` and filters by it.
There is deliberately NO method like "get any category by id": the only way
to load a category is together with its owner, so a bug elsewhere can't
leak another user's data.

Rules (unchanged):
  - repositories only talk to the database: select / add / delete
  - they never commit and never raise HTTP errors; services decide that

Android analogy: a Room DAO.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Category, CategoryType


class CategoryRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_categories(self, user_id: uuid.UUID, category_type: CategoryType | None) -> list[Category]:
        """The user's categories (optionally only INCOME or only EXPENSE), sorted for display."""
        statement = select(Category).where(Category.user_id == user_id)
        if category_type is not None:
            statement = statement.where(Category.type == category_type)
        statement = statement.order_by(Category.type, Category.name)
        return list(self.db.scalars(statement).all())

    def get_by_id(self, user_id: uuid.UUID, category_id: uuid.UUID) -> Category | None:
        """
        One category, but ONLY if it belongs to this user.
        Another user's category id returns None, exactly like an unknown id.
        """
        statement = select(Category).where(Category.id == category_id, Category.user_id == user_id)
        return self.db.scalars(statement).first()

    def get_by_name_and_type(self, user_id: uuid.UUID, name: str, category_type: CategoryType) -> Category | None:
        """Case-insensitive duplicate check within ONE user's categories."""
        statement = select(Category).where(
            Category.user_id == user_id,
            func.lower(Category.name) == name.lower(),
            Category.type == category_type,
        )
        return self.db.scalars(statement).first()

    def add(self, category: Category) -> Category:
        """
        Stage an INSERT. `flush` sends it inside the open transaction (so the
        row exists for later queries), but nothing is permanent until commit.
        """
        self.db.add(category)
        self.db.flush()
        return category

    def delete(self, category: Category) -> None:
        self.db.delete(category)
