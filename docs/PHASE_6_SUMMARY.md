# Phase 6: Recurring Transactions

## Phase Goal

Make recurring rules (rent, subscriptions, a weekly grocery budget) actually **create transactions**, on the server, on time, in the user's time zone, and never twice. The Android app stores these rules, but its `RecurringReminderWorker.doWork()` is empty, so today nothing is ever created.

## What Was Implemented

**Rules**
- `recurring_transactions` table:
  - the transaction template: title, amount, type, category, account, note;
  - the schedule: `frequency` (WEEKLY / MONTHLY / YEARLY), `start_date` (the anchor), `run_count`, `next_run_date`;
  - `is_enabled`.
- CRUD at `/api/v1/recurring-transactions`. The body rules are shared with transactions (moved to `app/services/rules.py`).
- Schedule rules:
  - a past `startDate` (up to 1 year back) creates the missed occurrences immediately;
  - changing `frequency` continues from the next pending date;
  - a new `startDate` must be today or later;
  - re-enabling a paused rule **skips** what was missed.

**Generator** (`app/services/recurring_generator.py`)
- Loop: claim one due rule (`FOR UPDATE SKIP LOCKED`), create its due occurrences, move its schedule, commit. Repeat until nothing is due.
- "Due" = `next_run_date <=` the user's **local** today, computed in SQL with `timezone(users.time_zone, now)`.
- Idempotency:
  - transactions now have `recurring_transaction_id` and `occurrence_date`;
  - `UNIQUE (recurring_transaction_id, occurrence_date)`;
  - inserts use `ON CONFLICT DO NOTHING`.
- Generated transactions are dated at 12:00 local time on their day. They show up in balances, budgets and reports like any other transaction.

**Who runs it**
- A background thread started and stopped by FastAPI's **lifespan**: once at startup, then every `RECURRING_INTERVAL_SECONDS` (default 3600).
- `python -m scripts.run_recurring`, the cron-job way.
- `POST /recurring-transactions/run`, the user's own "sync now".

**Dates and time**
- Anchor-based date maths (`app/core/recurrence.py`): Jan 31 monthly → Feb 28, **Mar 31**; Feb 29 yearly → Feb 28, …, Feb 29.
- An injectable **clock** (`app/core/clock.py`, `get_clock` dependency); tests freeze and move time.

**Database details**
- Deleting a rule keeps its transactions (`ON DELETE SET NULL`).
- Deleting its category or account deletes the rule (CASCADE, like budgets).
- A partial index on `next_run_date WHERE is_enabled`.

**Other**
- The demo seed adds the Android app's 2 rules (rent from next month, groceries from next week).
- 161 tests (34 new).

## Backend Concepts Demonstrated

- Background jobs; FastAPI lifespan (startup/shutdown); a stoppable thread (`threading.Event`)
- Idempotency: natural-key unique constraint + `INSERT ... ON CONFLICT DO NOTHING RETURNING`
- Job claiming with `SELECT ... FOR UPDATE SKIP LOCKED`; `populate_existing` after locking
- One commit per unit of work (side effect + bookkeeping together)
- Recurrence date maths: anchor rule, month-end clamping, leap years
- Local calendar dates vs moments; "due" per user's time zone, in SQL
- Testing time with an injected clock; overriding a FastAPI dependency
- Partial indexes; `ON DELETE SET NULL`; a storable derived value (`next_run_date`) and when that's OK
- Migrations: reusing an existing enum type (`create_type=False`), hand-adding CHECK constraints, transactional DDL, never editing an applied migration

## Data Flow

```text
Every hour (thread) / cron script / POST /run (one user)
  -> generate_due(db, clock)
       loop:
         SELECT rule, users.time_zone ... WHERE is_enabled AND users.is_active
           AND next_run_date <= CAST(timezone(users.time_zone, :now) AS DATE)
           ORDER BY next_run_date LIMIT 1 FOR UPDATE OF recurring_transactions SKIP LOCKED
         none? -> stop
         while next_run_date <= local today:
             INSERT INTO transactions (..., recurring_transaction_id, occurrence_date)
               ON CONFLICT ON CONSTRAINT uq_transactions_recurring_transaction_id_occurrence_date
               DO NOTHING RETURNING id
             run_count += 1; next_run_date = occurrence(start_date, frequency, run_count)
         COMMIT        (transactions + schedule together; lock released)
  -> RunResult(rules_processed, transactions_created)
```

## Important Files

- `app/core/recurrence.py`: `add_months`, `occurrence` (the anchor rule)
- `app/core/clock.py`: `Clock`, `FixedClock`, `get_clock`
- `app/core/scheduler.py`, `app/main.py` (lifespan), `scripts/run_recurring.py`
- `app/models/recurring_transaction.py`, and the new columns in `app/models/transaction.py`
- `alembic/versions/*_add_recurring_transactions.py`: three hand-edits, explained at the top
- `app/repositories/recurring_repository.py`: `claim_next_due`, `insert_generated_transaction`
- `app/services/recurring_generator.py`, `app/services/recurring_service.py`, `app/services/rules.py`
- `tests/test_recurrence_dates.py`, `tests/test_recurring.py`

## Important Classes

- `RecurringTransaction`: the rule (template + schedule)
- `RecurringScheduler`: start / run_once / stop
- `generate_due()` + `RunResult`: the job, callable from anywhere
- `RecurringService`: CRUD and schedule-editing rules
- `Clock` / `FixedClock`: real and frozen time

## API Added / Changed

| Method | Path | Result |
| --- | --- | --- |
| GET · POST | `/api/v1/recurring-transactions` | list (next first) · 201 (past-due occurrences created) · 422 body rules / start > 1 year ago |
| POST | `/api/v1/recurring-transactions/run` | `{rulesProcessed, transactionsCreated}` for your rules only · safe to repeat |
| GET · PATCH · DELETE | `/api/v1/recurring-transactions/{id}` | 200 · 200 (422 past start date, read-only fields) · 204 (transactions kept) · 404 not yours |
| GET | `/api/v1/transactions...` | responses now include `recurringTransactionId` |

## Problems Found And Fixed During This Phase

1. **Autogenerate tried to create `transaction_type` again.** We ran it to confirm: `type "transaction_type" already exists`. PostgreSQL rolled the whole migration back. Fixed with `postgresql.ENUM(..., create_type=False)`. Autogenerate also missed the new CHECK constraint and the new enum's drop in downgrade; both were added by hand.
2. **A CHECK constraint blocked deleting rules.** "Both recurring columns set or both empty" clashed with `ON DELETE SET NULL`, which only empties the foreign key. A test caught it (409 instead of 204). The constraint is now "a transaction from a rule must have an occurrence date".
3. **An edited migration that had already been applied.** After fixing (2) in the migration file, the dev database still had the old constraint, and the downgrade couldn't find the new name. Fixed the dev DB by hand, then proved a clean downgrade → upgrade. Lesson: downgrade *before* editing a migration.
4. **Stale data after locking.** The claim query uses `populate_existing=True`, so decisions are made on values read under the lock, not on the session's cached copy.

## Interview Notes

- *"How do you make a job safe to run twice?"* Give each unit of work a natural key with a unique constraint, insert with `ON CONFLICT DO NOTHING`, and commit the result together with the bookkeeping.
- *"Two servers both run the scheduler. Problem?"* No: `FOR UPDATE SKIP LOCKED` hands each rule to one worker, and the unique constraint stops duplicates even if that fails.
- *"Monthly on the 31st?"* Compute every occurrence from the anchor and clamp to the month's last day. Never step from the previous occurrence.
- *"The server was down for a week."* The next run catches up: each missed occurrence is created, dated on its own day. Pausing is different: resuming skips the paused period, because that's what users expect.
- *"How do you test code that depends on the time?"* Inject a clock, freeze it in tests, and move it to simulate time passing.
- *"Why not do this on the phone?"* The phone may be off, offline, or killed by the OS; the server is always on and is the single source of truth for every device.
- *"Thread in the API vs cron vs Celery?"* Keep the job in a plain idempotent function. A thread is simplest; cron is the most robust and decoupled; Celery is for many kinds of jobs, retries and queues. Any of them can call the same function.

## Learning Checklist

- [ ] Explain the anchor rule with Jan 31, and why "previous + 1 month" drifts
- [ ] Explain what each of the three safety nets in `recurring_generator.py` protects against
- [ ] In two psql windows: `BEGIN; SELECT * FROM recurring_transactions FOR UPDATE;` in one, then the same with `SKIP LOCKED` in the other; then try it without `SKIP LOCKED` and watch it wait
- [ ] Run `python -m scripts.run_recurring` twice in a row and explain the second result
- [ ] Explain why `next_run_date` is stored even though Phase 4 said "derive, don't store"
- [ ] Read `test_due_date_uses_the_users_time_zone` and explain both clock moments
- [ ] In Swagger: create a weekly rule with a start date 3 weeks ago and look at the transactions it created

## Future Improvements

- Phase 7: structured logging for job runs, and Docker Compose (API, database, and the job as a separate container, the cron way)
- An `endDate` or "after N times" for rules; DAILY frequency; "last day of the month" as an explicit option
- Reminders before a payment (push notifications), and moving a single occurrence ("pay rent on the 3rd this month")
- A job-run history table (when it ran, how many transactions it created, errors) for monitoring
