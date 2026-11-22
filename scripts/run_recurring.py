"""
Create all due recurring transactions once, then exit.

    python -m scripts.run_recurring

The "cron job" way to run the generator: instead of (or as well as) the
thread inside the API, an external scheduler runs this script, e.g. a
crontab line on a server:

    5 * * * *  cd /srv/spendwise-api && .venv/bin/python -m scripts.run_recurring

Safe to run at the same time as the API's own scheduler, and safe to run
twice: the generator is idempotent (see app/services/recurring_generator.py).
"""

from app.core.clock import Clock
from app.core.database import SessionLocal
from app.services.recurring_generator import generate_due


def main() -> None:
    with SessionLocal() as db:
        result = generate_due(db, Clock())
    print(f"Processed {result.rules_processed} rule(s), created {result.transactions_created} transaction(s).")


if __name__ == "__main__":
    main()
