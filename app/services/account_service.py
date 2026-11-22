"""
AccountService: business rules for accounts.
Created for ONE user, like CategoryService (see its docstring).

Phase 4: every public method returns an `AccountBalance` (the account plus
its income, expenses and current balance), so every account response the
app receives already shows the live balance.
"""

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models import Account, User
from app.repositories import AccountBalance, AccountRepository, TransactionRepository
from app.schemas import AccountCreate, AccountUpdate


class AccountService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user
        self.account_repository = AccountRepository(db)
        self.transaction_repository = TransactionRepository(db)

    def list_accounts(self) -> list[AccountBalance]:
        return self.account_repository.list_balances(self.user.id)

    def get_account(self, account_id: uuid.UUID) -> AccountBalance:
        found = self.account_repository.list_balances(self.user.id, account_id=account_id)
        if len(found) == 0:
            raise NotFoundError(f"Account {account_id} was not found.")
        return found[0]

    def create_account(self, data: AccountCreate) -> AccountBalance:
        self._ensure_name_is_free(data.name)

        account = Account(
            user_id=self.user.id,
            name=data.name,
            type=data.type,
            opening_balance=data.opening_balance,
            currency=data.currency or self.user.currency,  # default: the user's setting
        )
        self.account_repository.add(account)
        self.db.commit()
        self.db.refresh(account)  # load created_at / updated_at

        # A new account has no transactions yet: no need to ask the database.
        return AccountBalance(account=account, income=Decimal("0.00"), expenses=Decimal("0.00"))

    def update_account(self, account_id: uuid.UUID, data: AccountUpdate) -> AccountBalance:
        account = self._get_own_account(account_id)
        changes = data.model_dump(exclude_unset=True)

        new_name = changes.get("name")
        if new_name is not None and new_name.lower() != account.name.lower():
            self._ensure_name_is_free(new_name)

        # Transactions are always in their account's currency. Changing USD to
        # EUR would silently turn "$84.20" into "€84.20" for every past
        # transaction, so it's only allowed while the account is unused.
        new_currency = changes.get("currency")
        if new_currency is not None and new_currency != account.currency:
            used_by = self.transaction_repository.count_using_account(account.id)
            if used_by > 0:
                raise ConflictError(
                    f"Can't change the currency of '{account.name}': it has {used_by} transaction(s)."
                )

        for field_name, new_value in changes.items():
            if new_value is None:
                continue
            setattr(account, field_name, new_value)

        self.db.commit()
        # refresh(): re-read the stored row, so "200" from the client comes back
        # as the stored "200.00" (BudgetService.update_budget explains the
        # identity-map reason). Then get_account() adds the live totals.
        self.db.refresh(account)
        return self.get_account(account.id)

    def delete_account(self, account_id: uuid.UUID) -> None:
        account = self._get_own_account(account_id)

        used_by = self.transaction_repository.count_using_account(account.id)
        if used_by > 0:
            raise ConflictError(
                f"Account '{account.name}' is used by {used_by} transaction(s). "
                "Move or delete them first."
            )

        self.account_repository.delete(account)
        self.db.commit()

    # --------------------------------------------------------------- helpers

    def _get_own_account(self, account_id: uuid.UUID) -> Account:
        """The plain account row (no totals), for updates and deletes."""
        account = self.account_repository.get_by_id(self.user.id, account_id)
        if account is None:
            raise NotFoundError(f"Account {account_id} was not found.")
        return account

    def _ensure_name_is_free(self, name: str) -> None:
        existing = self.account_repository.get_by_name(self.user.id, name)
        if existing is not None:
            raise ConflictError(f"You already have an account named '{existing.name}'.")
