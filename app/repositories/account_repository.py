"""
AccountRepository: every database query for the `accounts` table.
Same patterns as CategoryRepository.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account


class AccountRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_accounts(self) -> list[Account]:
        return list(self.db.scalars(select(Account).order_by(Account.name)).all())

    def get_by_id(self, account_id: uuid.UUID) -> Account | None:
        return self.db.get(Account, account_id)

    def get_by_name(self, name: str) -> Account | None:
        """Case-insensitive: "bank" and "Bank" are the same account name."""
        statement = select(Account).where(func.lower(Account.name) == name.lower())
        return self.db.scalars(statement).first()

    def add(self, account: Account) -> Account:
        self.db.add(account)
        self.db.flush()
        return account

    def delete(self, account: Account) -> None:
        self.db.delete(account)
