"""
RecurringService: create, read, update and delete recurring rules, for ONE user.

Same body rules as transactions (shared in app/services/rules.py):
category and account must be yours, and the type must match the category.

Schedule rules (the interesting part):
  - startDate may be up to 1 year in the PAST when creating: the missed
    occurrences are created immediately ("rent since November").
  - Changing `frequency` continues from the next pending date; it never
    re-creates old dates.
  - Changing `startDate` restarts the schedule there; it must be today or later.
  - Re-enabling a paused rule SKIPS what was missed while paused (nobody
    wants 3 rent payments appearing at once after a holiday pause).

"Today" is always the user's LOCAL date (users.time_zone), from the
injected clock, so tests can pick any day they like.
"""

import uuid
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.exceptions import BusinessRuleError, NotFoundError
from app.core.recurrence import occurrence
from app.models import RecurringTransaction, User
from app.repositories.recurring_repository import RecurringRepository
from app.schemas import RecurringCreate, RecurringUpdate
from app.services.recurring_generator import RunResult, generate_due
from app.services.rules import ensure_type_matches_category, get_own_account, get_own_category

MAX_DAYS_IN_PAST = 366


class RecurringService:
    def __init__(self, db: Session, user: User, clock: Clock):
        self.db = db
        self.user = user
        self.clock = clock
        self.repository = RecurringRepository(db)

    # ------------------------------------------------------------------ READ

    def list_recurring(self) -> list[RecurringTransaction]:
        return self.repository.list_recurring(self.user.id)

    def get_recurring(self, recurring_id: uuid.UUID) -> RecurringTransaction:
        rule = self.repository.get_by_id(self.user.id, recurring_id)
        if rule is None:
            raise NotFoundError(f"Recurring transaction {recurring_id} was not found.")
        return rule

    # ----------------------------------------------------------------- WRITE

    def create_recurring(self, data: RecurringCreate) -> RecurringTransaction:
        category = get_own_category(self.db, self.user, data.category_id)
        account = get_own_account(self.db, self.user, data.account_id)
        ensure_type_matches_category(data.type, category)

        today = self._local_today()
        start_date = data.start_date
        if start_date is None:
            start_date = today
        if start_date < today - timedelta(days=MAX_DAYS_IN_PAST):
            raise BusinessRuleError("The start date can be at most 1 year in the past.")

        rule = RecurringTransaction(
            user_id=self.user.id,
            category_id=category.id,
            account_id=account.id,
            title=data.title,
            amount=data.amount,
            type=data.type,
            note=data.note,
            frequency=data.frequency,
            start_date=start_date,
            run_count=0,
            next_run_date=start_date,  # occurrence number 0 = the start date
            is_enabled=data.is_enabled,
        )
        self.repository.add(rule)
        self.db.commit()

        # Due today or in the past? Create those transactions right away.
        self.run_due()
        self.db.refresh(rule)
        return rule

    def update_recurring(self, recurring_id: uuid.UUID, data: RecurringUpdate) -> RecurringTransaction:
        rule = self.get_recurring(recurring_id)
        changes = data.model_dump(exclude_unset=True)
        today = self._local_today()

        # Body rules: check the FINAL category + type together (like transactions).
        new_category_id = changes.get("category_id") or rule.category_id
        new_type = changes.get("type") or rule.type
        category = get_own_category(self.db, self.user, new_category_id)
        ensure_type_matches_category(new_type, category)
        if changes.get("account_id") is not None:
            get_own_account(self.db, self.user, changes["account_id"])

        # Plain fields.
        for field_name in ["title", "amount", "type", "category_id", "account_id"]:
            new_value = changes.get(field_name)
            if new_value is not None:
                setattr(rule, field_name, new_value)
        if "note" in changes:
            rule.note = changes["note"]  # optional: null clears it

        # Schedule fields.
        new_frequency = changes.get("frequency")
        if new_frequency is not None and new_frequency != rule.frequency:
            # Re-anchor at the next pending date: nothing in the past changes.
            rule.frequency = new_frequency
            self._restart_schedule(rule, rule.next_run_date)

        new_start = changes.get("start_date")
        if new_start is not None and new_start != rule.start_date:
            if new_start < today:
                raise BusinessRuleError("A new start date can't be in the past.")
            self._restart_schedule(rule, new_start)

        new_enabled = changes.get("is_enabled")
        if new_enabled is not None and new_enabled != rule.is_enabled:
            rule.is_enabled = new_enabled
            if new_enabled:
                self._skip_missed_occurrences(rule, today)

        self.db.commit()
        self.run_due()  # e.g. a new start date of today
        self.db.refresh(rule)
        return rule

    def delete_recurring(self, recurring_id: uuid.UUID) -> None:
        """Deletes the RULE. Transactions it created stay (FK ON DELETE SET NULL)."""
        rule = self.get_recurring(recurring_id)
        self.repository.delete(rule)
        self.db.commit()

    def run_due(self) -> RunResult:
        """Generate this user's due transactions now ("sync now")."""
        return generate_due(self.db, self.clock, user_id=self.user.id)

    # --------------------------------------------------------------- helpers

    def _local_today(self) -> date:
        return self.clock.now().astimezone(ZoneInfo(self.user.time_zone)).date()

    def _restart_schedule(self, rule: RecurringTransaction, start_date: date) -> None:
        rule.start_date = start_date
        rule.run_count = 0
        rule.next_run_date = start_date

    def _skip_missed_occurrences(self, rule: RecurringTransaction, today: date) -> None:
        """Move next_run_date to the first occurrence on or after today."""
        while rule.next_run_date < today:
            rule.run_count = rule.run_count + 1
            rule.next_run_date = occurrence(rule.start_date, rule.frequency, rule.run_count)
