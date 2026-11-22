"""
AccountService: business rules for accounts.
Created for ONE user, like CategoryService (see its docstring).
"""

import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models import Account, User
from app.repositories import AccountRepository
from app.schemas import AccountCreate, AccountUpdate


class AccountService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user
        self.account_repository = AccountRepository(db)

    def list_accounts(self) -> list[Account]:
        return self.account_repository.list_accounts(self.user.id)

    def get_account(self, account_id: uuid.UUID) -> Account:
        account = self.account_repository.get_by_id(self.user.id, account_id)
        if account is None:
            raise NotFoundError(f"Account {account_id} was not found.")
        return account

    def create_account(self, data: AccountCreate) -> Account:
        self._ensure_name_is_free(data.name)

        account = Account(
            user_id=self.user.id,
            name=data.name,
            type=data.type,
            opening_balance=data.opening_balance,
            currency=data.currency,
        )
        self.account_repository.add(account)
        self.db.commit()
        self.db.refresh(account)  # load created_at / updated_at
        return account

    def update_account(self, account_id: uuid.UUID, data: AccountUpdate) -> Account:
        account = self.get_account(account_id)
        changes = data.model_dump(exclude_unset=True)

        new_name = changes.get("name")
        if new_name is not None and new_name.lower() != account.name.lower():
            self._ensure_name_is_free(new_name)

        for field_name, new_value in changes.items():
            if new_value is None:
                continue
            setattr(account, field_name, new_value)

        self.db.commit()
        self.db.refresh(account)
        return account

    def delete_account(self, account_id: uuid.UUID) -> None:
        # Phase 3 adds a rule here: refuse (409) while transactions use the account.
        account = self.get_account(account_id)
        self.account_repository.delete(account)
        self.db.commit()

    def _ensure_name_is_free(self, name: str) -> None:
        existing = self.account_repository.get_by_name(self.user.id, name)
        if existing is not None:
            raise ConflictError(f"You already have an account named '{existing.name}'.")
