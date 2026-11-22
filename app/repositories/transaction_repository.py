"""
TransactionRepository: every database query for the `transactions` table.

Filtering, searching, sorting and pagination happen IN THE DATABASE (SQL),
not in Python. The Android app loaded every transaction and filtered in
Kotlin; with thousands of rows that means sending them all over the network
just to show 20. Here PostgreSQL returns only the page that's needed.

As in every repository since Phase 2, all reads are filtered by user_id.
"""

import uuid
from collections.abc import Iterator

from sqlalchemy import ColumnElement, Row, func, or_, select
from sqlalchemy.orm import Session

from app.models import Account, Category, Transaction, TransactionSort
from app.schemas import TransactionFilters, TransactionMatchFilters

# Fixed sort options -> ORDER BY. `Transaction.id` is a final tie-breaker:
# without it, two rows with the same date could swap places between page 1
# and page 2 (and appear twice or not at all).
SORT_ORDER = {
    TransactionSort.NEWEST: [Transaction.occurred_at.desc(), Transaction.id.desc()],
    TransactionSort.OLDEST: [Transaction.occurred_at.asc(), Transaction.id.asc()],
    TransactionSort.HIGHEST_AMOUNT: [Transaction.amount.desc(), Transaction.occurred_at.desc(), Transaction.id.desc()],
    TransactionSort.LOWEST_AMOUNT: [Transaction.amount.asc(), Transaction.occurred_at.desc(), Transaction.id.desc()],
}


def escape_like(text: str) -> str:
    r"""
    In SQL LIKE patterns, % means "anything" and _ means "any one character".
    A user searching for "50%" means a literal percent sign, so we escape the
    special characters with a backslash: "50%" -> "50\%".
    """
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class TransactionRepository:
    def __init__(self, db: Session):
        self.db = db

    # ---------------------------------------------------------------- reads

    def list_transactions(self, user_id: uuid.UUID, filters: TransactionFilters) -> list[Transaction]:
        """
        One page of the user's transactions. SQL (roughly):
            SELECT * FROM transactions
            WHERE user_id = :user_id AND <filters>
            ORDER BY occurred_at DESC, id DESC
            LIMIT :limit OFFSET :offset
        """
        statement = (
            select(Transaction)
            .where(*self._conditions(user_id, filters))
            .order_by(*SORT_ORDER[filters.sort])
            .limit(filters.limit)
            .offset(filters.offset)
        )
        return list(self.db.scalars(statement).all())

    def count_transactions(self, user_id: uuid.UUID, filters: TransactionFilters) -> int:
        """How many transactions match the filters in total (ignores limit/offset)."""
        statement = select(func.count(Transaction.id)).where(*self._conditions(user_id, filters))
        return self.db.scalar(statement)

    def stream_for_export(self, user_id: uuid.UUID, filters: TransactionMatchFilters) -> Iterator[Row]:
        """
        EVERY matching transaction, oldest first, for the CSV export (Phase 7),
        WITHOUT loading them all into memory:

            SELECT t.occurred_at, t.title, t.type, t.amount, a.currency,
                   c.name, a.name, t.note, t.id
            FROM transactions t JOIN categories c ... JOIN accounts a ...
            WHERE <the same conditions as the list>
            ORDER BY t.occurred_at, t.id

        yield_per=500 -> a SERVER-SIDE CURSOR: PostgreSQL sends 500 rows, we
        write them out, then it sends the next 500. Memory use stays the same
        whether the user has 50 transactions or 500,000. A normal .all()
        would build one Python object per row first.

        Plain columns instead of whole ORM objects: cheaper, and the CSV only
        needs these values (plus the category and account NAMES, via JOINs).
        """
        statement = (
            select(
                Transaction.occurred_at,
                Transaction.title,
                Transaction.type,
                Transaction.amount,
                Account.currency,
                Category.name.label("category_name"),
                Account.name.label("account_name"),
                Transaction.note,
                Transaction.id,
            )
            .join(Category, Category.id == Transaction.category_id)
            .join(Account, Account.id == Transaction.account_id)
            .where(*self._conditions(user_id, filters))
            .order_by(Transaction.occurred_at, Transaction.id)
            .execution_options(yield_per=500)
        )
        yield from self.db.execute(statement)

    def get_by_id(self, user_id: uuid.UUID, transaction_id: uuid.UUID) -> Transaction | None:
        statement = select(Transaction).where(Transaction.id == transaction_id, Transaction.user_id == user_id)
        return self.db.scalars(statement).first()

    def count_using_category(self, category_id: uuid.UUID) -> int:
        """Used before deleting a category: is anything still pointing to it?"""
        return self.db.scalar(select(func.count(Transaction.id)).where(Transaction.category_id == category_id))

    def count_using_account(self, account_id: uuid.UUID) -> int:
        return self.db.scalar(select(func.count(Transaction.id)).where(Transaction.account_id == account_id))

    # --------------------------------------------------------------- writes

    def add(self, transaction: Transaction) -> Transaction:
        self.db.add(transaction)
        self.db.flush()
        return transaction

    def delete(self, transaction: Transaction) -> None:
        self.db.delete(transaction)

    # -------------------------------------------------------------- helpers

    def _conditions(self, user_id: uuid.UUID, filters: TransactionMatchFilters) -> list[ColumnElement[bool]]:
        """
        Build the WHERE conditions ONCE, so the page query and the count query
        can never disagree about which rows match.
        """
        conditions: list[ColumnElement[bool]] = [Transaction.user_id == user_id]

        if filters.type is not None:
            conditions.append(Transaction.type == filters.type)
        if filters.category_id is not None:
            conditions.append(Transaction.category_id == filters.category_id)
        if filters.account_id is not None:
            conditions.append(Transaction.account_id == filters.account_id)

        # Half-open range [date_from, date_to): from is included, to is excluded.
        if filters.date_from is not None:
            conditions.append(Transaction.occurred_at >= filters.date_from)
        if filters.date_to is not None:
            conditions.append(Transaction.occurred_at < filters.date_to)

        if filters.search:
            pattern = f"%{escape_like(filters.search)}%"
            # ILIKE = case-insensitive LIKE. `note` may be NULL; NULL ILIKE ... is
            # simply "not a match", so no special handling is needed.
            conditions.append(
                or_(
                    Transaction.title.ilike(pattern, escape="\\"),
                    Transaction.note.ilike(pattern, escape="\\"),
                )
            )

        return conditions
