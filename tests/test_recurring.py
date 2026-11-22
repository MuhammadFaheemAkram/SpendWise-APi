"""
Tests for /api/v1/recurring-transactions and the generator (Phase 6).

FAKE CLOCK: the `clock` fixture freezes "now" at 2026-11-22 12:00 UTC and
replaces the app's clock (app.dependency_overrides[get_clock]). Tests move
time forward with clock.set(...), then call POST /run, exactly what the
hourly background job would do at that moment.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update

from app.core.clock import FixedClock, get_clock
from app.main import app
from app.models import RecurringTransaction, Transaction, User
from app.services.recurring_generator import generate_due
from tests.conftest import TestSessionLocal

URL = "/api/v1/recurring-transactions"
TRANSACTIONS = "/api/v1/transactions"


def at(text: str) -> datetime:
    """at("2026-12-01 12:00") -> that moment in UTC."""
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


@pytest.fixture
def clock(client):
    """Frozen time for the app. Depends on `client`, which clears overrides afterwards."""
    fake = FixedClock(at("2026-11-22 12:00"))
    app.dependency_overrides[get_clock] = lambda: fake
    return fake


@pytest.fixture
def refs(user_client):
    categories = user_client.get("/api/v1/categories").json()
    by_name = {c["name"]: c["id"] for c in categories}
    bank = user_client.post("/api/v1/accounts", json={"name": "Bank", "type": "BANK"}).json()
    by_name["bank"] = bank["id"]
    return by_name


@pytest.fixture
def make_rule(user_client, refs, clock):
    """Factory: make_rule(startDate="2026-12-01") -> monthly rent of 1200.00 from Bank."""

    def _make(**overrides) -> dict:
        payload = {
            "title": "Apartment rent",
            "amount": "1200.00",
            "type": "EXPENSE",
            "categoryId": refs["Bills"],
            "accountId": refs["bank"],
            "frequency": "MONTHLY",
            "startDate": "2026-12-01",
        }
        payload.update(overrides)
        response = user_client.post(URL, json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make


def run(client) -> dict:
    response = client.post(f"{URL}/run")
    assert response.status_code == 200
    return response.json()


def generated(client, rule_id: str) -> list[dict]:
    """The transactions a rule created, oldest first."""
    items = client.get(TRANSACTIONS, params={"sort": "OLDEST", "limit": 100}).json()["items"]
    return [t for t in items if t["recurringTransactionId"] == rule_id]


# -------------------------------------------------------------- create


def test_create_rule_in_the_future(user_client, make_rule):
    rule = make_rule()

    assert rule["frequency"] == "MONTHLY"
    assert rule["startDate"] == "2026-12-01"
    assert rule["nextRunDate"] == "2026-12-01"
    assert rule["runCount"] == 0
    assert rule["currency"] == "USD"
    assert rule["isEnabled"] is True
    assert generated(user_client, rule["id"]) == []  # nothing due yet


def test_rule_starting_today_creates_todays_transaction(user_client, make_rule):
    rule = make_rule(frequency="WEEKLY", startDate="2026-11-22")  # "today" on the fake clock

    transactions = generated(user_client, rule["id"])
    assert len(transactions) == 1
    assert transactions[0]["occurredAt"] == "2026-11-22T12:00:00Z"  # noon, user's zone (UTC)
    assert rule["runCount"] == 1
    assert rule["nextRunDate"] == "2026-11-29"


def test_start_date_defaults_to_today(user_client, refs, clock):
    response = user_client.post(
        URL,
        json={"title": "Gym", "amount": "30", "type": "EXPENSE", "categoryId": refs["Health"],
              "accountId": refs["bank"], "frequency": "MONTHLY"},
    )

    assert response.json()["startDate"] == "2026-11-22"
    assert response.json()["nextRunDate"] == "2026-12-22"


def test_past_start_date_catches_up(user_client, make_rule):
    rule = make_rule(startDate="2026-09-01")

    transactions = generated(user_client, rule["id"])
    assert [t["occurredAt"] for t in transactions] == [
        "2026-09-01T12:00:00Z",
        "2026-10-01T12:00:00Z",
        "2026-11-01T12:00:00Z",
    ]
    assert transactions[0]["title"] == "Apartment rent"
    assert transactions[0]["amount"] == "1200.00"
    assert rule["runCount"] == 3
    assert rule["nextRunDate"] == "2026-12-01"


def test_start_date_more_than_a_year_ago_is_422(user_client, refs, clock):
    response = user_client.post(
        URL,
        json={"title": "Old", "amount": "1", "type": "EXPENSE", "categoryId": refs["Bills"],
              "accountId": refs["bank"], "frequency": "WEEKLY", "startDate": "2025-11-01"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "The start date can be at most 1 year in the past."


@pytest.mark.parametrize(
    "change",
    [
        {"categoryId": "salary"},  # EXPENSE rule with an INCOME category
        {"amount": "0"},
        {"frequency": "DAILY"},
        {"title": "x"},
    ],
)
def test_invalid_rule_is_422(user_client, refs, clock, change):
    payload = {"title": "Rent", "amount": "10", "type": "EXPENSE", "categoryId": refs["Bills"],
               "accountId": refs["bank"], "frequency": "MONTHLY"}
    if change.get("categoryId") == "salary":
        change = {"categoryId": refs["Salary"]}
    payload.update(change)

    assert user_client.post(URL, json=payload).status_code == 422


def test_other_users_account_is_422(user_client, other_client, refs, clock):
    others = other_client.post("/api/v1/accounts", json={"name": "Theirs", "type": "CASH"}).json()

    response = user_client.post(
        URL,
        json={"title": "Rent", "amount": "10", "type": "EXPENSE", "categoryId": refs["Bills"],
              "accountId": others["id"], "frequency": "MONTHLY"},
    )

    assert response.status_code == 422


# ----------------------------------------------------- running over time


def test_run_creates_due_transactions_once(user_client, make_rule, clock):
    rule = make_rule(startDate="2026-12-01")

    before = run(user_client)  # Nov 22: nothing due
    clock.set(at("2026-12-01 08:00"))
    first = run(user_client)
    second = run(user_client)  # same moment again: must not duplicate

    assert before == {"rulesProcessed": 0, "transactionsCreated": 0}
    assert first == {"rulesProcessed": 1, "transactionsCreated": 1}
    assert second == {"rulesProcessed": 0, "transactionsCreated": 0}
    assert len(generated(user_client, rule["id"])) == 1
    assert user_client.get(f"{URL}/{rule['id']}").json()["nextRunDate"] == "2027-01-01"


def test_monthly_on_the_31st_over_time(user_client, make_rule, clock):
    rule = make_rule(startDate="2027-01-31")

    for moment in ["2027-01-31 12:00", "2027-02-28 12:00", "2027-03-31 12:00", "2027-04-30 12:00"]:
        clock.set(at(moment))
        run(user_client)

    dates = [t["occurredAt"][:10] for t in generated(user_client, rule["id"])]
    assert dates == ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30"]


def test_due_date_uses_the_users_time_zone(user_client, make_rule, clock):
    """20:00 UTC on Nov 30 is already Dec 1 (01:00) in Karachi."""
    user_client.patch("/api/v1/auth/me", json={"timeZone": "Asia/Karachi"})
    rule = make_rule(startDate="2026-12-01")

    clock.set(at("2026-11-30 18:59"))  # 23:59 in Karachi: not yet
    not_yet = run(user_client)
    clock.set(at("2026-11-30 20:00"))  # 01:00 Dec 1 in Karachi: due
    due = run(user_client)

    assert not_yet["transactionsCreated"] == 0
    assert due["transactionsCreated"] == 1
    # Dated at NOON in Karachi = 07:00 UTC.
    assert generated(user_client, rule["id"])[0]["occurredAt"] == "2026-12-01T07:00:00Z"


def test_utc_user_waits_until_utc_midnight(user_client, make_rule, clock):
    make_rule(startDate="2026-12-01")

    clock.set(at("2026-11-30 20:00"))

    assert run(user_client)["transactionsCreated"] == 0


# --------------------------------------------------------------- update


def test_pause_and_resume_skips_missed_occurrences(user_client, make_rule, clock):
    rule = make_rule(startDate="2026-12-01")
    user_client.patch(f"{URL}/{rule['id']}", json={"isEnabled": False})

    clock.set(at("2027-03-15 12:00"))
    while_paused = run(user_client)
    resumed = user_client.patch(f"{URL}/{rule['id']}", json={"isEnabled": True}).json()

    assert while_paused["transactionsCreated"] == 0
    # Dec, Jan, Feb, Mar were missed while paused: skipped, not created all at once.
    assert generated(user_client, rule["id"]) == []
    assert resumed["nextRunDate"] == "2027-04-01"
    assert resumed["isEnabled"] is True


def test_changing_frequency_continues_from_the_next_date(user_client, make_rule):
    rule = make_rule(startDate="2026-12-01")

    patched = user_client.patch(f"{URL}/{rule['id']}", json={"frequency": "WEEKLY"}).json()

    assert patched["frequency"] == "WEEKLY"
    assert patched["startDate"] == "2026-12-01"  # re-anchored at the pending date
    assert patched["nextRunDate"] == "2026-12-01"
    assert patched["runCount"] == 0


def test_new_start_date_must_not_be_in_the_past(user_client, make_rule):
    rule = make_rule(startDate="2026-12-01")

    past = user_client.patch(f"{URL}/{rule['id']}", json={"startDate": "2026-11-01"})
    future = user_client.patch(f"{URL}/{rule['id']}", json={"startDate": "2026-12-15"})

    assert past.status_code == 422
    assert future.json()["nextRunDate"] == "2026-12-15"


def test_patch_other_fields_and_read_only_fields(user_client, make_rule):
    rule = make_rule()

    patched = user_client.patch(f"{URL}/{rule['id']}", json={"amount": "1250", "note": "New lease"})
    read_only = user_client.patch(f"{URL}/{rule['id']}", json={"runCount": 5})

    assert patched.json()["amount"] == "1250.00"
    assert patched.json()["note"] == "New lease"
    assert read_only.status_code == 422


# --------------------------------------------------- delete / ownership


def test_deleting_a_rule_keeps_its_transactions(user_client, make_rule):
    rule = make_rule(startDate="2026-10-01")  # creates Oct + Nov
    transaction_ids = [t["id"] for t in generated(user_client, rule["id"])]

    deleted = user_client.delete(f"{URL}/{rule['id']}")

    assert deleted.status_code == 204
    for transaction_id in transaction_ids:
        kept = user_client.get(f"{TRANSACTIONS}/{transaction_id}").json()
        assert kept["recurringTransactionId"] is None  # ON DELETE SET NULL


def test_other_users_cannot_see_or_run_your_rules(user_client, other_client, make_rule, clock):
    rule = make_rule(startDate="2026-12-01")
    clock.set(at("2026-12-01 12:00"))

    assert other_client.get(f"{URL}/{rule['id']}").status_code == 404
    assert other_client.get(URL).json() == []
    assert run(other_client)["transactionsCreated"] == 0  # /run only touches YOUR rules
    assert run(user_client)["transactionsCreated"] == 1


def test_list_is_sorted_by_next_run_date(user_client, make_rule):
    make_rule(title="Insurance", frequency="YEARLY", startDate="2027-03-01")
    make_rule(title="Rent", startDate="2026-12-01")

    titles = [r["title"] for r in user_client.get(URL).json()]

    assert titles == ["Rent", "Insurance"]


# ------------------------------------------- generator safety nets (DB level)


def test_generator_runs_for_all_users(user_client, other_client, make_rule):
    make_rule(startDate="2026-12-01")
    other_refs = other_client.get("/api/v1/categories").json()
    bills = [c for c in other_refs if c["name"] == "Bills"][0]
    account = other_client.post("/api/v1/accounts", json={"name": "Bank", "type": "BANK"}).json()
    other_client.post(
        URL,
        json={"title": "Their rent", "amount": "900", "type": "EXPENSE", "categoryId": bills["id"],
              "accountId": account["id"], "frequency": "MONTHLY", "startDate": "2026-12-01"},
    )

    with TestSessionLocal() as db:
        result = generate_due(db, FixedClock(at("2026-12-01 12:00")))

    assert result.rules_processed == 2
    assert result.transactions_created == 2


def test_insert_is_idempotent_even_if_the_schedule_was_not_saved(user_client, make_rule):
    """Simulate a crash AFTER the insert but BEFORE the schedule moved on."""
    rule = make_rule(startDate="2026-12-01")
    later = FixedClock(at("2026-12-01 12:00"))
    with TestSessionLocal() as db:
        generate_due(db, later)
        # Put the schedule back, as if the old next_run_date had been kept.
        db.execute(
            update(RecurringTransaction)
            .where(RecurringTransaction.title == "Apartment rent")
            .values(run_count=0, next_run_date=datetime(2026, 12, 1).date())
        )
        db.commit()

        again = generate_due(db, later)

    assert again.rules_processed == 1
    assert again.transactions_created == 0  # ON CONFLICT DO NOTHING: no second Dec 1 rent
    assert len(generated(user_client, rule["id"])) == 1


def test_a_locked_rule_is_skipped_not_waited_for(user_client, make_rule):
    """FOR UPDATE SKIP LOCKED: while another worker holds the rule, we skip it."""
    make_rule(startDate="2026-12-01")
    later = FixedClock(at("2026-12-01 12:00"))

    with TestSessionLocal() as other_worker, TestSessionLocal() as this_worker:
        # The "other worker" locks the rule and keeps its transaction open.
        other_worker.execute(select(RecurringTransaction).with_for_update()).all()

        while_locked = generate_due(this_worker, later)  # returns at once; does not hang
        other_worker.rollback()  # the other worker gives the row back
        after_release = generate_due(this_worker, later)

    assert while_locked.transactions_created == 0
    assert after_release.transactions_created == 1


def test_disabled_users_are_skipped(user_client, make_rule):
    make_rule(startDate="2026-12-01")
    with TestSessionLocal() as db:
        db.execute(update(User).values(is_active=False))
        db.commit()
        result = generate_due(db, FixedClock(at("2026-12-01 12:00")))

    assert result.transactions_created == 0


def test_generated_transactions_appear_in_reports_and_balances(user_client, make_rule, refs):
    make_rule(startDate="2026-10-01")  # Oct + Nov rent, 1200 each

    bank = user_client.get(f"/api/v1/accounts/{refs['bank']}").json()
    november = user_client.get("/api/v1/reports/monthly", params={"month": "2026-11"}).json()

    assert bank["expenses"] == "2400.00"
    assert november["totalExpense"] == "1200.00"


def test_generated_transaction_must_have_an_occurrence_date(user_client, make_rule):
    """CHECK (recurring_transaction_id IS NULL OR occurrence_date IS NOT NULL)."""
    make_rule(startDate="2026-11-01")
    with TestSessionLocal() as db:
        transaction = db.scalars(select(Transaction)).first()
        transaction.occurrence_date = None  # still linked to its rule
        with pytest.raises(Exception, match="ck_transactions_generated_has_occurrence_date"):
            db.commit()


# ------------------------------------------------------------- scheduler


def test_scheduler_thread_runs_at_start_and_stops_quickly(user_client, make_rule):
    """The real thread, on the test database, with a fake clock."""
    import time

    from app.core.scheduler import RecurringScheduler

    rule = make_rule(startDate="2026-12-01")
    scheduler = RecurringScheduler(TestSessionLocal, interval_seconds=3600, clock=FixedClock(at("2026-12-01 12:00")))

    scheduler.start()  # runs once immediately, then would sleep for an hour
    deadline = time.monotonic() + 5
    while len(generated(user_client, rule["id"])) == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    started_at = time.monotonic()
    scheduler.stop()  # must NOT wait for the hour: the Event wakes the thread

    assert len(generated(user_client, rule["id"])) == 1
    assert time.monotonic() - started_at < 2
    assert scheduler._thread is not None and not scheduler._thread.is_alive()


def test_scheduler_survives_a_failing_run():
    """An exception inside a run is logged, not raised: the thread must keep going."""
    from app.core.scheduler import RecurringScheduler

    def broken_session_factory():
        raise RuntimeError("database is down")

    scheduler = RecurringScheduler(broken_session_factory, interval_seconds=3600)

    result = scheduler.run_once()

    assert result.transactions_created == 0
