"""
RecurringRepository: queries for the `recurring_transactions` table, plus the
two special queries the background job needs (claim a due rule, insert a
generated transaction safely).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, cast, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import RecurringTransaction, Transaction, TransactionType, User

# Name made by the naming convention in app/models/base.py.
GENERATED_UNIQUE = "uq_transactions_recurring_transaction_id_occurrence_date"


class RecurringRepository:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------ CRUD reads

    def list_recurring(self, user_id: uuid.UUID) -> list[RecurringTransaction]:
        """The user's rules, next to run first."""
        statement = (
            select(RecurringTransaction)
            .where(RecurringTransaction.user_id == user_id)
            .order_by(RecurringTransaction.next_run_date, RecurringTransaction.title, RecurringTransaction.id)
        )
        return list(self.db.scalars(statement).all())

    def get_by_id(self, user_id: uuid.UUID, recurring_id: uuid.UUID) -> RecurringTransaction | None:
        statement = select(RecurringTransaction).where(
            RecurringTransaction.id == recurring_id,
            RecurringTransaction.user_id == user_id,
        )
        return self.db.scalars(statement).first()

    def add(self, recurring: RecurringTransaction) -> RecurringTransaction:
        self.db.add(recurring)
        self.db.flush()
        return recurring

    def delete(self, recurring: RecurringTransaction) -> None:
        self.db.delete(recurring)

    # ------------------------------------------------------ background job

    def claim_next_due(
        self, now: datetime, user_id: uuid.UUID | None = None
    ) -> tuple[RecurringTransaction, str] | None:
        """
        Find ONE due rule and LOCK it for this database transaction:

            SELECT recurring_transactions.*, users.time_zone
            FROM recurring_transactions JOIN users ON users.id = recurring_transactions.user_id
            WHERE recurring_transactions.is_enabled
              AND users.is_active
              AND next_run_date <= CAST(timezone(users.time_zone, :now) AS DATE)
            ORDER BY next_run_date, id
            LIMIT 1
            FOR UPDATE OF recurring_transactions SKIP LOCKED

        "Due" means: next_run_date is today or earlier IN THE USER'S TIME ZONE.
        `timezone(users.time_zone, :now)` turns the current moment into each
        user's local clock time, so one query works for users everywhere.
        (At 20:00 UTC on Nov 30 it's already Dec 1 in Karachi, so a Karachi
        rent due on Dec 1 is picked; a London one waits 4 more hours.)

        FOR UPDATE ... SKIP LOCKED: the "job queue" pattern.
          - FOR UPDATE locks the row until this transaction commits, so no
            other worker can process the same rule at the same time.
          - SKIP LOCKED makes another worker SKIP a locked row instead of
            waiting for it, and take the next due rule.
        Two servers can run the job together without doing the same work twice.

        Returns (rule, the owner's time zone), or None when nothing is due.
        """
        local_today = cast(func.timezone(User.time_zone, now), Date)
        statement = (
            select(RecurringTransaction, User.time_zone)
            .join(User, User.id == RecurringTransaction.user_id)
            .where(
                RecurringTransaction.is_enabled,  # matches the partial index's WHERE is_enabled
                User.is_active,
                RecurringTransaction.next_run_date <= local_today,
            )
            .order_by(RecurringTransaction.next_run_date, RecurringTransaction.id)
            .limit(1)
            .with_for_update(of=RecurringTransaction, skip_locked=True)
            # If this session already holds an older copy of the row (the
            # identity map, Phase 4), overwrite it with what we just read
            # UNDER THE LOCK. Deciding with stale values would defeat the lock.
            .execution_options(populate_existing=True)
        )
        if user_id is not None:
            statement = statement.where(RecurringTransaction.user_id == user_id)

        row = self.db.execute(statement).first()
        if row is None:
            return None
        return row[0], row[1]

    def insert_generated_transaction(
        self,
        rule: RecurringTransaction,
        occurrence_date: date,
        occurred_at: datetime,
    ) -> bool:
        """
        Create the transaction for one occurrence, unless it already exists:

            INSERT INTO transactions (...) VALUES (...)
            ON CONFLICT ON CONSTRAINT uq_transactions_recurring_transaction_id_occurrence_date
            DO NOTHING
            RETURNING id

        ON CONFLICT DO NOTHING: if this rule already has a transaction for this
        date (the job ran twice, or crashed after inserting), PostgreSQL skips
        the row instead of raising an error. RETURNING tells us which happened:
        a row back = inserted, nothing back = it was already there.

        Returns True if a new transaction was created.
        """
        amount: Decimal = rule.amount
        transaction_type: TransactionType = rule.type
        statement = (
            pg_insert(Transaction)
            .values(
                id=uuid.uuid4(),
                user_id=rule.user_id,
                category_id=rule.category_id,
                account_id=rule.account_id,
                title=rule.title,
                amount=amount,
                type=transaction_type,
                occurred_at=occurred_at,
                note=rule.note,
                recurring_transaction_id=rule.id,
                occurrence_date=occurrence_date,
            )
            .on_conflict_do_nothing(constraint=GENERATED_UNIQUE)
            .returning(Transaction.id)
        )
        inserted = self.db.execute(statement).first()
        return inserted is not None
