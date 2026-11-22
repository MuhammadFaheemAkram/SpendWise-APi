"""
The recurring-transaction GENERATOR (Phase 6): turns due rules into real
transactions. Called by:
  - the background scheduler thread       (app/core/scheduler.py), every hour
  - the cron-style script                 (scripts/run_recurring.py)
  - POST /recurring-transactions/run      ("sync now", only your own rules)
  - creating or re-enabling a rule        (so past-due occurrences appear at once)

THE LOOP
--------
    repeat:
        claim ONE due rule (row locked, others skip it)       -> none left? stop
        while its next_run_date <= the user's local today:
            insert the transaction for that date              (skipped if it exists)
            run_count += 1, next_run_date = next occurrence
        COMMIT                                                 (releases the lock)

THREE SAFETY NETS, from outermost to innermost
----------------------------------------------
1. FOR UPDATE SKIP LOCKED: two workers never hold the same rule at once.
2. One COMMIT per rule: the insert AND the schedule move are saved together
   (all or nothing). A crash between rules loses nothing; a crash in the
   middle of a rule rolls that rule back, and it's simply retried next run.
3. UNIQUE (recurring_transaction_id, occurrence_date) + ON CONFLICT DO NOTHING:
   even if something above fails, the database refuses a second "rent for
   Dec 1". Running the job twice is harmless: the job is IDEMPOTENT.

CATCH-UP
--------
If the server was down for 3 weeks, a weekly rule is 3 occurrences behind,
and all 3 are created on the next run, each dated on its own day.

TIME OF DAY
-----------
A generated transaction is dated at 12:00 in the user's time zone on its
day. Noon is far from midnight (so the day is never wrong after a time-zone
conversion) and never inside a daylight-saving switch (those happen at night).
"""

import logging
from dataclasses import dataclass
from datetime import datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.recurrence import occurrence
from app.repositories.recurring_repository import RecurringRepository

logger = logging.getLogger(__name__)

GENERATED_TIME_OF_DAY = time(12, 0)

# Upper limit of occurrences created for one rule in one database transaction.
# Start dates can be at most ~1 year in the past (53 weekly occurrences), so
# this is never reached in practice; it stops a bug from looping forever.
MAX_OCCURRENCES_PER_CLAIM = 100


@dataclass
class RunResult:
    rules_processed: int = 0
    transactions_created: int = 0


def generate_due(db: Session, clock: Clock, user_id: UUID | None = None) -> RunResult:
    """
    Create every transaction that is due at `clock.now()`.
    `user_id` limits the run to one user's rules (None = everyone's).
    """
    repository = RecurringRepository(db)
    now = clock.now()
    result = RunResult()

    while True:
        claimed = repository.claim_next_due(now, user_id=user_id)
        if claimed is None:
            db.rollback()  # end the (read-only) transaction the SELECT started
            break

        rule, time_zone = claimed
        zone = ZoneInfo(time_zone)
        local_today = now.astimezone(zone).date()

        created_now = 0
        while rule.next_run_date <= local_today and created_now < MAX_OCCURRENCES_PER_CLAIM:
            occurrence_date = rule.next_run_date
            occurred_at = datetime.combine(occurrence_date, GENERATED_TIME_OF_DAY, tzinfo=zone)

            inserted = repository.insert_generated_transaction(rule, occurrence_date, occurred_at)
            if inserted:
                result.transactions_created = result.transactions_created + 1

            # Move the schedule on, ALWAYS from the anchor (see app/core/recurrence.py).
            rule.run_count = rule.run_count + 1
            rule.next_run_date = occurrence(rule.start_date, rule.frequency, rule.run_count)
            created_now = created_now + 1

        db.commit()  # this rule's transactions + its new schedule, together; lock released
        result.rules_processed = result.rules_processed + 1

        if created_now == 0:
            # The database said "due" but Python's local date said "not yet".
            # Shouldn't happen (both use the same IANA zone rules); stop rather
            # than claim the same rule forever.
            logger.warning("Rule %s was claimed but nothing was due; stopping this run.", rule.id)
            break

    return result
