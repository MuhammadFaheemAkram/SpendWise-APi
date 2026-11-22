"""
Create (or repair) the local demo user and its starter data.

Run from the project root (virtual env active):
    python -m scripts.seed_demo_user

It reads the password from DEMO_USER_PASSWORD in .env, then:
  1. creates demo@spendwise.app if missing, or sets its password if it exists
     (the Phase 2 migration created it with an unusable placeholder password)
  2. adds any missing default categories
  3. adds the Android app's 3 demo accounts if missing

Safe to run many times. Log in afterwards in Swagger (/docs -> Authorize) with
username = demo@spendwise.app and the password from .env.

Replaces Phase 1's scripts/seed_defaults.py: since Phase 2, data always belongs
to a user, and every NEW user gets the default categories at registration.
"""

from decimal import Decimal

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import Account, AccountType, User
from app.repositories import AccountRepository, UserRepository
from app.services.defaults import add_default_categories

DEMO_EMAIL = "demo@spendwise.app"

DEMO_ACCOUNTS = [
    # (name, type, opening_balance) - Decimal from a STRING keeps it exact.
    ("Cash", AccountType.CASH, Decimal("280.00")),
    ("Bank", AccountType.BANK, Decimal("3700.00")),
    ("Wallet", AccountType.WALLET, Decimal("300.00")),
]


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

        # One commit: all of it or nothing.
        db.commit()

    print(f"\nDone. Log in as {DEMO_EMAIL} with the DEMO_USER_PASSWORD from .env.")


if __name__ == "__main__":
    seed()
