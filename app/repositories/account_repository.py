"""
AccountRepository: every database query for the `accounts` table.
Same ownership rule as CategoryRepository: every read is filtered by user_id.

Phase 4 adds BALANCES. The current balance is a DERIVED value:

    balance = opening_balance + (all INCOME) - (all EXPENSE)

PostgreSQL calculates it every time it's read; it is never stored, so it can
never drift out of sync with the transactions.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, Transaction, TransactionType

ZERO = Decimal("0.00")


@dataclass
class AccountBalance:
    """
    One account plus the totals of its transactions (Android: AccountBalance).
    Not a table: it's what the balance query returns.
    """

    account: Account
    income: Decimal
    expenses: Decimal

    @property
    def balance(self) -> Decimal:
        return self.account.opening_balance + self.income - self.expenses


class AccountRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_balances(self, user_id: uuid.UUID, account_id: uuid.UUID | None = None) -> list[AccountBalance]:
        """
        Every account of the user WITH its income and expense totals, in ONE query:

            SELECT accounts.*,
                   COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'INCOME'),  0.00) AS income,
                   COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'EXPENSE'), 0.00) AS expenses
            FROM accounts
            LEFT OUTER JOIN transactions t ON t.account_id = accounts.id
            WHERE accounts.user_id = ?
            GROUP BY accounts.id
            ORDER BY accounts.name

        Each piece, and why:
          - LEFT OUTER JOIN: keeps accounts that have NO transactions yet.
            A plain (inner) JOIN would drop a brand-new account from the list.
          - GROUP BY accounts.id: one result row per account; SUM adds up that
            account's transactions. (PostgreSQL allows selecting all account
            columns here because `id` is the primary key.)
          - SUM(...) FILTER (WHERE ...): two different sums in one pass.
          - COALESCE(..., 0.00): the SUM of zero rows is NULL, not 0.

        Android equivalent: CalculateAccountBalanceUseCase loads EVERY
        transaction into memory and sums them in Kotlin. Here only one row
        per account leaves the database.

        Pass `account_id` to get just one account (still a list: 0 or 1 items).
        """
        income_total = func.coalesce(
            func.sum(Transaction.amount).filter(Transaction.type == TransactionType.INCOME),
            ZERO,
        )
        expense_total = func.coalesce(
            func.sum(Transaction.amount).filter(Transaction.type == TransactionType.EXPENSE),
            ZERO,
        )

        statement = (
            select(Account, income_total, expense_total)
            .outerjoin(Transaction, Transaction.account_id == Account.id)
            .where(Account.user_id == user_id)
            .group_by(Account.id)
            .order_by(Account.name)
        )
        if account_id is not None:
            statement = statement.where(Account.id == account_id)

        balances = []
        for account, income, expenses in self.db.execute(statement).all():
            balances.append(AccountBalance(account=account, income=income, expenses=expenses))
        return balances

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
