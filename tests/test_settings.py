"""
Tests for per-user settings (Phase 7): GET/PATCH /settings, the default
currency, and the budget start day.
"""

from datetime import UTC, date, datetime

import pytest

from app.core.months import current_month, month_range

URL = "/api/v1/settings"


# ------------------------------------------------------------- endpoints


def test_default_settings(user_client):
    assert user_client.get(URL).json() == {
        "timeZone": "UTC",
        "currency": "USD",
        "budgetStartDay": 1,
        "notificationsEnabled": True,
    }


def test_patch_settings(user_client):
    response = user_client.patch(
        URL, json={"timeZone": "Asia/Karachi", "currency": "pkr", "budgetStartDay": 25, "notificationsEnabled": False}
    )

    assert response.status_code == 200
    assert response.json() == {
        "timeZone": "Asia/Karachi",
        "currency": "PKR",  # normalized like every currency
        "budgetStartDay": 25,
        "notificationsEnabled": False,
    }
    assert user_client.get(URL).json()["budgetStartDay"] == 25  # stored
    assert user_client.get("/api/v1/auth/me").json()["timeZone"] == "Asia/Karachi"  # same column


@pytest.mark.parametrize(
    "body",
    [
        {"budgetStartDay": 0},
        {"budgetStartDay": 29},  # Feb 29 / 30 / 31 don't always exist
        {"currency": "EURO"},
        {"timeZone": "Mars/Base"},
        {"darkModeEnabled": True},  # a per-device setting: stays on the phone
    ],
)
def test_invalid_settings_are_422(user_client, body):
    response = user_client.patch(URL, json=body)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_settings_need_login(client):
    assert client.get(URL).status_code == 401


# ------------------------------------------------------- default currency


def test_currency_setting_is_the_default_everywhere(user_client):
    user_client.patch(URL, json={"currency": "EUR"})
    food = [c for c in user_client.get("/api/v1/categories").json() if c["name"] == "Food"][0]

    account = user_client.post("/api/v1/accounts", json={"name": "Girokonto", "type": "BANK"}).json()
    budget = user_client.post(
        "/api/v1/budgets", json={"categoryId": food["id"], "month": "2026-11", "limitAmount": "300"}
    ).json()
    report = user_client.get("/api/v1/reports/monthly", params={"month": "2026-11"}).json()
    explicit = user_client.post("/api/v1/accounts", json={"name": "Dollars", "type": "BANK", "currency": "USD"}).json()

    assert account["currency"] == "EUR"
    assert budget["currency"] == "EUR"
    assert report["currency"] == "EUR"
    assert explicit["currency"] == "USD"  # an explicit value still wins


# ------------------------------------------------------ budget start day


def test_month_range_with_start_day():
    start, end = month_range(date(2026, 11, 1), "UTC", start_day=25)

    assert start.isoformat() == "2026-11-25T00:00:00+00:00"
    assert end.isoformat() == "2026-12-25T00:00:00+00:00"


def test_month_range_with_start_day_crosses_the_year():
    start, end = month_range(date(2026, 12, 1), "UTC", start_day=25)

    assert end.isoformat() == "2027-01-25T00:00:00+00:00"


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        ("2026-11-24", date(2026, 10, 1)),  # still in the cycle that began Oct 25
        ("2026-11-25", date(2026, 11, 1)),  # new cycle starts today
        ("2027-01-10", date(2026, 12, 1)),  # Dec 25 - Jan 24 is labelled December
    ],
)
def test_current_month_with_start_day(today, expected):
    now = datetime.fromisoformat(today).replace(hour=12, tzinfo=UTC)

    assert current_month("UTC", start_day=25, now=now) == expected


@pytest.fixture
def food_and_cash(user_client):
    food = [c for c in user_client.get("/api/v1/categories").json() if c["name"] == "Food"][0]
    cash = user_client.post("/api/v1/accounts", json={"name": "Cash", "type": "CASH"}).json()
    return food["id"], cash["id"]


def spend(user_client, food_id, cash_id, amount, occurred_at):
    response = user_client.post(
        "/api/v1/transactions",
        json={"title": "Food", "amount": amount, "type": "EXPENSE", "categoryId": food_id,
              "accountId": cash_id, "occurredAt": occurred_at},
    )
    assert response.status_code == 201


def test_budget_uses_the_start_day(user_client, food_and_cash):
    food_id, cash_id = food_and_cash
    user_client.patch(URL, json={"budgetStartDay": 25})
    spend(user_client, food_id, cash_id, "10.00", "2026-11-24T12:00:00Z")  # October cycle
    spend(user_client, food_id, cash_id, "20.00", "2026-11-25T00:00:00Z")  # November cycle starts
    spend(user_client, food_id, cash_id, "40.00", "2026-12-24T23:59:59Z")  # still November cycle
    spend(user_client, food_id, cash_id, "80.00", "2026-12-25T00:00:00Z")  # December cycle

    budget = user_client.post(
        "/api/v1/budgets", json={"categoryId": food_id, "month": "2026-11", "limitAmount": "100"}
    ).json()

    assert budget["spent"] == "60.00"  # 20 + 40


def test_trend_buckets_use_the_start_day(user_client, food_and_cash):
    food_id, cash_id = food_and_cash
    user_client.patch(URL, json={"budgetStartDay": 25})
    spend(user_client, food_id, cash_id, "10.00", "2026-11-24T12:00:00Z")
    spend(user_client, food_id, cash_id, "20.00", "2026-11-25T12:00:00Z")

    months = user_client.get(
        "/api/v1/reports/trend", params={"months": 2, "endMonth": "2026-11"}
    ).json()["months"]

    assert [(m["month"], m["expenses"]) for m in months] == [("2026-10", "10.00"), ("2026-11", "20.00")]


def test_start_day_1_is_the_calendar_month(user_client, food_and_cash):
    food_id, cash_id = food_and_cash
    spend(user_client, food_id, cash_id, "5.00", "2026-11-30T23:00:00Z")

    report = user_client.get("/api/v1/reports/monthly", params={"month": "2026-11"}).json()

    assert report["totalExpense"] == "5.00"
