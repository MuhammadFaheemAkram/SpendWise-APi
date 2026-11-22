"""
Create (or repair) the local demo user and its starter data.

Run from the project root (virtual env active):
    python -m scripts.seed_demo_user

It reads the password from DEMO_USER_PASSWORD in .env, then:
  1. creates demo@spendwise.app if missing, or sets its password if it exists
     (the Phase 2 migration created it with an unusable placeholder password)
  2. adds any missing default categories
  3. adds the Android app's 3 demo accounts if missing
  4. adds the Android app's 5 demo transactions if the user has none yet
     (dated in the CURRENT month, so "this month" screens show something)
  5. adds the Android app's 4 demo budgets for the current month, if missing

Safe to run many times. Log in afterwards in Swagger (/docs -> Authorize) with
username = demo@spendwise.app and the password from .env.

Replaces Phase 1's scripts/seed_defaults.py: since Phase 2, data always belongs
to a user, and every NEW user gets the default categories at registration.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.core.months import current_month
from app.models import Account, AccountType, Budget, CategoryType, Transaction, TransactionType, User
from app.repositories import (
    AccountRepository,
    BudgetRepository,
    CategoryRepository,
    TransactionRepository,
    UserRepository,
)
from app.services.defaults import add_default_categories

DEMO_EMAIL = "demo@spendwise.app"

DEMO_ACCOUNTS = [
    # (name, type, opening_balance) - Decimal from a STRING keeps it exact.
    ("Cash", AccountType.CASH, Decimal("280.00")),
    ("Bank", AccountType.BANK, Decimal("3700.00")),
    ("Wallet", AccountType.WALLET, Decimal("300.00")),
]


DEMO_TRANSACTIONS = [
    # (title, amount, type, category name, account name, day of month, note)
    ("Monthly salary", Decimal("5200.00"), TransactionType.INCOME, "Salary", "Bank", 1, "Demo payroll deposit"),
    ("Apartment rent", Decimal("1200.00"), TransactionType.EXPENSE, "Bills", "Bank", 2, "Recurring housing payment"),
    ("Freelance invoice", Decimal("1000.00"), TransactionType.INCOME, "Freelance", "Bank", 3, "Demo client project"),
    ("Grocery market", Decimal("84.20"), TransactionType.EXPENSE, "Food", "Cash", 5, None),
    ("Train card top-up", Decimal("40.00"), TransactionType.EXPENSE, "Transport", "Wallet", 7, "Commute"),
]


DEMO_BUDGETS = [
    # (EXPENSE category name, monthly limit) - the Android app's demo budgets.
    # Their `spentAmount` (420, 96, ...) is NOT copied: spent is calculated.
    ("Food", Decimal("600.00")),
    ("Transport", Decimal("220.00")),
    ("Shopping", Decimal("350.00")),
    ("Bills", Decimal("1450.00")),
]


def add_demo_transactions(db: Session, user: User) -> int:
    """The Android demo transactions, on days 1-7 of the current month at 12:00 UTC."""
    already = db.scalar(select(func.count(Transaction.id)).where(Transaction.user_id == user.id))
    if already > 0:
        return 0  # never duplicate, and never mix demo rows into real data

    category_repository = CategoryRepository(db)
    account_repository = AccountRepository(db)
    transaction_repository = TransactionRepository(db)
    first_of_month = datetime.now(UTC).replace(day=1, hour=12, minute=0, second=0, microsecond=0)

    added = 0
    for title, amount, transaction_type, category_name, account_name, day, note in DEMO_TRANSACTIONS:
        category = category_repository.get_by_name_and_type(user.id, category_name, CategoryType(transaction_type))
        account = account_repository.get_by_name(user.id, account_name)
        transaction = Transaction(
            user_id=user.id,
            category_id=category.id,
            account_id=account.id,
            title=title,
            amount=amount,
            type=transaction_type,
            occurred_at=first_of_month + timedelta(days=day - 1),
            note=note,
        )
        transaction_repository.add(transaction)
        added = added + 1
    return added


def add_demo_budgets(db: Session, user: User) -> int:
    """The Android demo budgets, for the current month (UTC), in USD."""
    category_repository = CategoryRepository(db)
    budget_repository = BudgetRepository(db)
    month = current_month()

    added = 0
    for category_name, limit_amount in DEMO_BUDGETS:
        category = category_repository.get_by_name_and_type(user.id, category_name, CategoryType.EXPENSE)
        if category is None:
            continue  # the user deleted this default category
        if budget_repository.find(user.id, category.id, month) is not None:
            continue  # already there: never duplicate
        budget = Budget(
            user_id=user.id,
            category_id=category.id,
            month=month,
            limit_amount=limit_amount,
            currency="USD",
        )
        budget_repository.add(budget)
        added = added + 1
    return added


def seed() -> None:
    password = settings.demo_user_password
    if not password or len(password) < 8:
        raise SystemExit("Set DEMO_USER_PASSWORD (at least 8 characters) in .env first.")

    with SessionLocal() as db:
        user_repository = UserRepository(db)
        account_repository = AccountRepository(db)

        user = user_repository.get_by_email(DEMO_EMAIL)
        if user is None:
            user = User(email=DEMO_EMAIL, full_name="Demo User", hashed_password=hash_password(password))
            user_repository.add(user)
            print(f"  + user      {DEMO_EMAIL}")
        else:
            user.hashed_password = hash_password(password)
            user.is_active = True
            print(f"  = user      {DEMO_EMAIL} (password set from .env)")

        added_categories = add_default_categories(db, user)
        print(f"  + {added_categories} default categories")

        added_accounts = 0
        for name, account_type, opening_balance in DEMO_ACCOUNTS:
            if account_repository.get_by_name(user.id, name) is not None:
                continue
            account = Account(
                user_id=user.id,
                name=name,
                type=account_type,
                opening_balance=opening_balance,
                currency="USD",
            )
            account_repository.add(account)
            added_accounts = added_accounts + 1
        print(f"  + {added_accounts} demo accounts")

        added_transactions = add_demo_transactions(db, user)
        print(f"  + {added_transactions} demo transactions")

        added_budgets = add_demo_budgets(db, user)
        print(f"  + {added_budgets} demo budgets for this month")

        # One commit: all of it or nothing.
        db.commit()

    print(f"\nDone. Log in as {DEMO_EMAIL} with the DEMO_USER_PASSWORD from .env.")


if __name__ == "__main__":
    seed()
