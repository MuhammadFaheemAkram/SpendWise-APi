"""
The WORKER process: runs the recurring-transaction scheduler on its own,
without the web API (Phase 7).

    python -m scripts.run_worker

In Docker Compose the system runs as separate processes, each with one job:

    api     answers HTTP requests                 (RECURRING_SCHEDULER_ENABLED=false)
    worker  creates recurring transactions hourly (this script)

Why split them? The API can run many copies for traffic, and restart for a
deploy, without affecting the job; a slow job never slows requests down. It
would still be SAFE to run the scheduler inside every API copy (SKIP LOCKED
+ the unique constraint), just wasteful.

Stops cleanly on SIGTERM (what `docker stop` sends) or Ctrl+C.
"""

import logging
import signal
import threading

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging import setup_logging
from app.core.scheduler import RecurringScheduler

logger = logging.getLogger("app.worker")


def main() -> None:
    setup_logging(settings.log_level, settings.log_json)
    stop_requested = threading.Event()

    def request_stop(signal_number, frame) -> None:
        logger.info("Stop signal received.")
        stop_requested.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    scheduler = RecurringScheduler(SessionLocal, settings.recurring_interval_seconds)
    scheduler.start()
    logger.info("Worker running. Every %s s it creates due recurring transactions.", settings.recurring_interval_seconds)

    stop_requested.wait()  # sleep here until a signal arrives
    scheduler.stop()
    logger.info("Worker stopped.")


if __name__ == "__main__":
    main()
