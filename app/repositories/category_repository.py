"""
CategoryRepository: every database query for the `categories` table.

Rules (same as movie-explorer-api):
  - repositories only talk to the database: select / add / delete
  - they never commit and never raise HTTP errors; services decide that

SQLAlchemy 2.0 query style:
    statement = select(Category).where(Category.type == CategoryType.EXPENSE)
    categories = self.db.scalars(statement).all()

Android analogy: a Room DAO.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Category, CategoryType


class CategoryRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_categories(self, category_type: CategoryType | None) -> list[Category]:
        """All categories (optionally only INCOME or only EXPENSE), sorted for display."""
        statement = select(Category)
        if category_type is not None:
            statement = statement.where(Category.type == category_type)
        statement = statement.order_by(Category.type, Category.name)
        return list(self.db.scalars(statement).all())

    def get_by_id(self, category_id: uuid.UUID) -> Category | None:
        # db.get() looks up by primary key.
        return self.db.get(Category, category_id)

    def get_by_name_and_type(self, name: str, category_type: CategoryType) -> Category | None:
        """Case-insensitive duplicate check: "food" and "Food" count as the same name."""
        statement = select(Category).where(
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
