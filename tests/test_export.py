"""Tests for GET /api/v1/transactions/export.csv (Phase 7)."""

import csv
import io
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.clock import FixedClock, get_clock
from app.main import app
from app.models import Transaction, TransactionType
from tests.conftest import TestSessionLocal

URL = "/api/v1/transactions/export.csv"
HEADER = ["date", "title", "type", "amount", "currency", "category", "account", "note", "id"]


@pytest.fixture
def refs(user_client):
    categories = {c["name"]: c["id"] for c in user_client.get("/api/v1/categories").json()}
    cash = user_client.post("/api/v1/accounts", json={"name": "Cash", "type": "CASH"}).json()
    return {"food": categories["Food"], "salary": categories["Salary"], "cash": cash["id"]}


@pytest.fixture
def add(user_client, refs):
    def _add(title, amount, occurred_at, transaction_type="EXPENSE", note=None):
        category = refs["salary"] if transaction_type == "INCOME" else refs["food"]
        response = user_client.post(
            "/api/v1/transactions",
            json={"title": title, "amount": amount, "type": transaction_type, "categoryId": category,
                  "accountId": refs["cash"], "occurredAt": occurred_at, "note": note},
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _add


def parse(response) -> list[list[str]]:
    text = response.content.decode("utf-8")
    assert text.startswith("﻿")  # the BOM for Excel
    return list(csv.reader(io.StringIO(text.removeprefix("﻿"))))


def test_export_contents(user_client, add):
    add("Groceries", "84.20", "2026-11-05T12:00:00Z", note="weekly shop")
    add("Salary", "5200", "2026-11-01T09:00:00Z", transaction_type="INCOME")

    response = user_client.get(URL)
    rows = parse(response)

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert rows[0] == HEADER
    # Oldest first.
    assert rows[1][:8] == ["2026-11-01 09:00", "Salary", "INCOME", "5200.00", "USD", "Salary", "Cash", ""]
    assert rows[2][:8] == ["2026-11-05 12:00", "Groceries", "EXPENSE", "84.20", "USD", "Food", "Cash", "weekly shop"]
    uuid.UUID(rows[2][8])
    assert len(rows) == 3


def test_export_uses_the_users_time_zone(user_client, add):
    user_client.patch("/api/v1/settings", json={"timeZone": "Asia/Karachi"})
    add("Late dinner", "30", "2026-11-30T20:00:00Z")

    rows = parse(user_client.get(URL))

    assert rows[1][0] == "2026-12-01 01:00"  # local time, for people and spreadsheets


def test_export_applies_the_filters(user_client, add):
    add("Old", "1", "2026-10-15T12:00:00Z")
    add("November coffee", "3.50", "2026-11-10T12:00:00Z")
    add("November pay", "100", "2026-11-11T12:00:00Z", transaction_type="INCOME")

    response = user_client.get(
        URL,
        params={"type": "EXPENSE", "dateFrom": "2026-11-01T00:00:00Z", "dateTo": "2026-12-01T00:00:00Z"},
    )

    titles = [row[1] for row in parse(response)[1:]]
    assert titles == ["November coffee"]


def test_export_is_only_your_data(other_client, add):
    add("Mine", "1", "2026-11-10T12:00:00Z")

    rows = parse(other_client.get(URL))

    assert rows == [HEADER]  # header only


def test_formula_injection_is_neutralized(user_client, add):
    add('=HYPERLINK("http://evil.example","Click")', "1", "2026-11-10T12:00:00Z", note="+1 call me")

    row = parse(user_client.get(URL))[1]

    assert row[1] == "'=HYPERLINK(\"http://evil.example\",\"Click\")"
    assert row[7] == "'+1 call me"


def test_file_name_uses_the_date(user_client, client):
    app.dependency_overrides[get_clock] = lambda: FixedClock(datetime(2026, 11, 22, 9, 0, tzinfo=UTC))

    response = user_client.get(URL)

    assert response.headers["content-disposition"] == 'attachment; filename="spendwise-transactions-2026-11-22.csv"'


def test_many_rows_stream_in_chunks(user_client, refs):
    """450 rows: more than two 200-row chunks, so chunk boundaries are exercised."""
    user_id = uuid.UUID(user_client.get("/api/v1/auth/me").json()["id"])
    start = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    with TestSessionLocal() as db:
        for i in range(450):
            db.add(
                Transaction(
                    user_id=user_id,
                    category_id=uuid.UUID(refs["food"]),
                    account_id=uuid.UUID(refs["cash"]),
                    title=f"Item {i}",
                    amount=Decimal("1.00"),
                    type=TransactionType.EXPENSE,
                    occurred_at=start + timedelta(hours=i),
                )
            )
        db.commit()

    rows = parse(user_client.get(URL))

    assert len(rows) == 451  # header + 450
    assert rows[1][1] == "Item 0"
    assert rows[-1][1] == "Item 449"
    assert len({row[8] for row in rows[1:]}) == 450  # no row repeated or lost


def test_export_errors_use_the_normal_error_shape(user_client, client):
    bad = user_client.get(URL, params={"dateFrom": "2026-12-01T00:00:00Z", "dateTo": "2026-11-01T00:00:00Z"})
    anonymous = client.get(URL)

    assert bad.status_code == 422
    assert bad.json()["code"] == "VALIDATION_ERROR"
    assert anonymous.status_code == 401
