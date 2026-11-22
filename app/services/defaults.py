"""
Starter data every new user gets.

The values mirror the Android app's FakeFinanceApiData, so a new account looks
the same as the old demo app. Used by AuthService.register() and by the demo
seed script, so the list lives in ONE place.
"""

from sqlalchemy.orm import Session

from app.models import Category, CategoryType, User
from app.repositories import CategoryRepository

DEFAULT_CATEGORIES = [
    # (name, type, icon_name, color_hex)
    ("Food", CategoryType.EXPENSE, "restaurant", "#2F855A"),
    ("Transport", CategoryType.EXPENSE, "directions_car", "#2B6CB0"),
    ("Shopping", CategoryType.EXPENSE, "shopping_bag", "#B7791F"),
    ("Bills", CategoryType.EXPENSE, "receipt", "#C53030"),
    ("Entertainment", CategoryType.EXPENSE, "movie", "#805AD5"),
    ("Health", CategoryType.EXPENSE, "favorite", "#319795"),
    ("Salary", CategoryType.INCOME, "work", "#047857"),
    ("Freelance", CategoryType.INCOME, "laptop", "#0E7490"),
]


def add_default_categories(db: Session, user: User) -> int:
    """
    Give `user` the default categories they don't have yet.
    Returns how many were added. Does NOT commit (the caller decides).
    """
    category_repository = CategoryRepository(db)
    added = 0
    for name, category_type, icon_name, color_hex in DEFAULT_CATEGORIES:
        if category_repository.get_by_name_and_type(user.id, name, category_type) is not None:
            continue
        category = Category(
            user_id=user.id,
            name=name,
            type=category_type,
            icon_name=icon_name,
            color_hex=color_hex,
            is_default=True,
        )
        category_repository.add(category)
        added = added + 1
    return added
