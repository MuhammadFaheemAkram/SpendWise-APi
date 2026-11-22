"""
A minimal background scheduler (Phase 6): one thread that runs the recurring
generator every RECURRING_INTERVAL_SECONDS (default: 1 hour).

    app starts  -> lifespan() in main.py calls scheduler.start()
    every hour  -> run_once(): new DB session -> generate_due() -> close
    app stops   -> scheduler.stop() wakes the thread and waits for it

Why a hand-written thread and not a library? It's ~40 lines you can read
completely. In production you'd usually pick one of:
  - a cron job / Kubernetes CronJob running `python -m scripts.run_recurring`
  - APScheduler (in-process, cron-like schedules)
  - Celery beat + workers (when there are many kinds of background jobs)
The generator itself doesn't care who calls it.

RUNNING SEVERAL COPIES IS SAFE
------------------------------
`fastapi run --workers 4`, or 3 servers behind a load balancer, means 4 or 3
of these threads. They don't coordinate at all, and don't need to: the
generator claims rules with FOR UPDATE SKIP LOCKED and inserts with
ON CONFLICT DO NOTHING (see recurring_generator.py), so the same rent is
never created twice.

Android analogy: WorkManager's PeriodicWorkRequest, but on the server, where
it runs even when the phone is off.
"""

import logging
import threading

from sqlalchemy.orm import sessionmaker

from app.core.clock import Clock
from app.services.recurring_generator import RunResult, generate_due

logger = logging.getLogger(__name__)


class RecurringScheduler:
    def __init__(self, session_factory: sessionmaker, interval_seconds: int, clock: Clock | None = None):
        self.session_factory = session_factory
        self.interval_seconds = interval_seconds
        self.clock = clock or Clock()
        # An Event is a thread-safe flag. wait(timeout) sleeps until the
        # timeout OR until someone calls set(), so stop() is instant.
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        # daemon=True: never keeps the process alive on its own.
        self._thread = threading.Thread(target=self._loop, name="recurring-scheduler", daemon=True)
        self._thread.start()
        logger.info("Recurring scheduler started (every %s s).", self.interval_seconds)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def run_once(self) -> RunResult:
        """One pass, with its own session. Errors are logged, never raised:
        one bad run must not kill the thread (the next run retries)."""
        try:
            with self.session_factory() as db:
                result = generate_due(db, self.clock)
            if result.transactions_created > 0:
                logger.info(
                    "Recurring run: %s rule(s), %s transaction(s) created.",
                    result.rules_processed,
                    result.transactions_created,
                )
            return result
        except Exception:
            logger.exception("Recurring run failed; will retry next interval.")
            return RunResult()

    def _loop(self) -> None:
        # Run straight away at startup (catch up after downtime), then on the interval.
        while not self._stop_event.is_set():
            self.run_once()
            self._stop_event.wait(self.interval_seconds)
