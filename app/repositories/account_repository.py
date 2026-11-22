"""
AccountRepository: every database query for the `accounts` table.
Same ownership rule as CategoryRepository: every read is filtered by user_id.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account


class AccountRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_accounts(self, user_id: uuid.UUID) -> list[Account]:
        statement = select(Account).where(Account.user_id == user_id).order_by(Account.name)
        return list(self.db.scalars(statement).all())

    def get_by_id(self, user_id: uuid.UUID, account_id: uuid.UUID) -> Account | None:
        """One account, but only if it belongs to this user (otherwise None)."""
        statement = select(Account).where(Account.id == account_id, Account.user_id == user_id)
        return self.db.scalars(statement).first()

    def get_by_name(self, user_id: uuid.UUID, name: str) -> Account | None:
        """Case-insensitive: "bank" and "Bank" are the same name for one user."""
        statement = select(Account).where(
            Account.user_id == user_id,
            func.lower(Account.name) == name.lower(),
        )
        return self.db.scalars(statement).first()

    def add(self, account: Account) -> Account:
        self.db.add(account)
        self.db.flush()
        return account

    def delete(self, account: Account) -> None:
        self.db.delete(account)
