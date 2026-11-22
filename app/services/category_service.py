"""
CategoryService: business rules for categories.

Responsibilities:
  - enforce rules ("no duplicate name within the same type")
  - coordinate repositories
  - commit the transaction (one commit per use case)
  - raise our own errors (NotFoundError / ConflictError), never HTTP errors

PHASE 2 - OWNERSHIP: a service object is created FOR ONE USER
(`CategoryService(db, current_user)`). Every method uses `self.user.id`, so no
method can forget to filter by owner. Another user's category id behaves
exactly like an id that doesn't exist (404).

Android analogy: your use cases (AddCategoryUseCase, DeleteCategoryUseCase, ...).
"""

import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models import Category, CategoryType, User
from app.repositories import CategoryRepository, TransactionRepository
from app.schemas import CategoryCreate, CategoryUpdate


class CategoryService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user  # the logged-in user; every query is scoped to them
        self.category_repository = CategoryRepository(db)
        self.transaction_repository = TransactionRepository(db)

    def list_categories(self, category_type: CategoryType | None) -> list[Category]:
        return self.category_repository.list_categories(self.user.id, category_type)

    def get_category(self, category_id: uuid.UUID) -> Category:
        category = self.category_repository.get_by_id(self.user.id, category_id)
        if category is None:
            raise NotFoundError(f"Category {category_id} was not found.")
        return category

    def create_category(self, data: CategoryCreate) -> Category:
        self._ensure_name_is_free(data.name, data.type)

        category = Category(
            user_id=self.user.id,  # the new category belongs to the logged-in user
            name=data.name,
            type=data.type,
            icon_name=data.icon_name,
            color_hex=data.color_hex.upper(),
            is_default=False,  # only registration creates default categories
        )
        self.category_repository.add(category)
        self.db.commit()
        # Reload the values PostgreSQL generated (created_at, updated_at).
        self.db.refresh(category)
        return category

    def update_category(self, category_id: uuid.UUID, data: CategoryUpdate) -> Category:
        category = self.get_category(category_id)

        # Only the fields present in the JSON body, e.g. {"colorHex": "#000000"}.
        changes = data.model_dump(exclude_unset=True)

        new_name = changes.get("name")
        if new_name is not None and new_name.lower() != category.name.lower():
            self._ensure_name_is_free(new_name, category.type)

        if changes.get("color_hex") is not None:
            changes["color_hex"] = changes["color_hex"].upper()

        for field_name, new_value in changes.items():
            if new_value is None:
                continue  # columns are NOT NULL: an explicit null is ignored
            setattr(category, field_name, new_value)  # same as category.<field_name> = new_value

        self.db.commit()
        self.db.refresh(category)  # reload updated_at set by PostgreSQL
        return category

    def delete_category(self, category_id: uuid.UUID) -> None:
        category = self.get_category(category_id)

        # A category that transactions still use can't be deleted (409).
        # The foreign key would refuse too, but this check gives a message
        # the user can act on. (The FK remains the safety net, e.g. if a
        # transaction is added between this check and the delete.)
        used_by = self.transaction_repository.count_using_category(category.id)
        if used_by > 0:
            raise ConflictError(
                f"Category '{category.name}' is used by {used_by} transaction(s). "
                "Move or delete them first."
            )

        self.category_repository.delete(category)
        self.db.commit()

    # ------------------------------------------------------------------ helpers

    def _ensure_name_is_free(self, name: str, category_type: CategoryType) -> None:
        existing = self.category_repository.get_by_name_and_type(self.user.id, name, category_type)
        if existing is not None:
            raise ConflictError(f"You already have an {category_type} category named '{existing.name}'.")
