"""
Seed the default categories and the demo accounts.

Run from the project root (virtual env active):
    python -m scripts.seed_defaults

The values mirror the Android app's FakeFinanceApiData, so the app looks the
same once it talks to this API. Safe to run many times: existing names are skipped.

(Phase 2 note: once users exist, default categories will be created for each
new user at sign-up instead of globally.)
"""

from decimal import Decimal

from app.core.database import SessionLocal
from app.models import Account, AccountType, Category, CategoryType
from app.repositories import AccountRepository, CategoryRepository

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

DEMO_ACCOUNTS = [
    # (name, type, opening_balance) - Decimal from a STRING keeps it exact.
    ("Cash", AccountType.CASH, Decimal("280.00")),
    ("Bank", AccountType.BANK, Decimal("3700.00")),
    ("Wallet", AccountType.WALLET, Decimal("300.00")),
]


def seed() -> None:
    created = 0
    skipped = 0

    # `with` closes the session automatically at the end.
    with SessionLocal() as db:
        category_repository = CategoryRepository(db)
        account_repository = AccountRepository(db)

        for name, category_type, icon_name, color_hex in DEFAULT_CATEGORIES:
            if category_repository.get_by_name_and_type(name, category_type) is not None:
                skipped = skipped + 1
                continue
            category = Category(
                name=name,
                type=category_type,
                icon_name=icon_name,
                color_hex=color_hex,
                is_default=True,
            )
            category_repository.add(category)
            print(f"  + category  {category_type:<7} {name}")
            created = created + 1

        for name, account_type, opening_balance in DEMO_ACCOUNTS:
            if account_repository.get_by_name(name) is not None:
                skipped = skipped + 1
                continue
            account = Account(name=name, type=account_type, opening_balance=opening_balance, currency="USD")
            account_repository.add(account)
            print(f"  + account   {account_type:<7} {name} ({opening_balance} USD)")
            created = created + 1

        # One commit for everything: either all rows are saved or none.
        db.commit()

    print(f"\nDone. Created {created}, skipped {skipped} (already existed).")


if __name__ == "__main__":
    seed()
