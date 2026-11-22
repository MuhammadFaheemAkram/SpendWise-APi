"""
Tests for the user's time zone (Phase 5): setting it, and how it moves month
boundaries for budgets.

The key example used throughout:
    2026-11-30T20:00:00Z  =  Dec 1, 01:00 in Karachi (UTC+5)
So it is NOVEMBER for a UTC user and DECEMBER for a Karachi user.
"""

from datetime import date

import pytest

from app.core.months import current_month, month_range
from tests.conftest import TEST_PASSWORD

ME = "/api/v1/auth/me"
LATE_NOVEMBER_UTC = "2026-11-30T20:00:00Z"  # already December 1st in Karachi


# ---------------------------------------------------------------- helpers


def test_month_range_in_karachi():
    start, end = month_range(date(2026, 11, 1), "Asia/Karachi")

    assert start.isoformat() == "2026-11-01T00:00:00+05:00"
    assert end.isoformat() == "2026-12-01T00:00:00+05:00"


def test_month_range_handles_daylight_saving_time():
    """New York changes from summer time (UTC-4) to winter time (UTC-5) on Nov 1, 2026."""
    start, end = month_range(date(2026, 11, 1), "America/New_York")

    assert start.utcoffset().total_seconds() == -4 * 3600  # Nov 1 00:00 is still EDT
    assert end.utcoffset().total_seconds() == -5 * 3600  # Dec 1 00:00 is EST


def test_current_month_depends_on_the_zone():
    # Can't freeze the clock here; just check it gives a first day of a month.
    assert current_month("Pacific/Kiritimati").day == 1
    assert current_month("UTC").day == 1


# ------------------------------------------------------------------- API


def test_register_with_and_without_time_zone(client):
    with_zone = client.post(
        "/api/v1/auth/register",
        json={"email": "k@example.com", "password": TEST_PASSWORD, "fullName": "K", "timeZone": "Asia/Karachi"},
    )
    without_zone = client.post(
        "/api/v1/auth/register",
        json={"email": "u@example.com", "password": TEST_PASSWORD, "fullName": "U"},
    )

    assert with_zone.json()["timeZone"] == "Asia/Karachi"
    assert without_zone.json()["timeZone"] == "UTC"


@pytest.mark.parametrize("zone", ["Mars/Olympus", "+05:00", "PKT", ""])
def test_unknown_time_zone_is_422(client, zone):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "x@example.com", "password": TEST_PASSWORD, "fullName": "X", "timeZone": zone},
    )

    assert response.status_code == 422


def test_patch_me_changes_name_and_time_zone(user_client):
    response = user_client.patch(ME, json={"fullName": "Ali Khan", "timeZone": "Europe/Berlin"})

    assert response.status_code == 200
    assert response.json()["fullName"] == "Ali Khan"
    assert response.json()["timeZone"] == "Europe/Berlin"
    assert user_client.get(ME).json()["timeZone"] == "Europe/Berlin"  # stored


def test_patch_me_rejects_bad_zone_and_other_fields(user_client):
    assert user_client.patch(ME, json={"timeZone": "Nowhere/City"}).status_code == 422
    assert user_client.patch(ME, json={"email": "new@example.com"}).status_code == 422


def test_patch_me_needs_a_token(client):
    assert client.patch(ME, json={"timeZone": "UTC"}).status_code == 401


# ------------------------------------------------- budgets use the zone


@pytest.fixture
def food_and_cash(user_client):
    categories = user_client.get("/api/v1/categories").json()
    food = [c for c in categories if c["name"] == "Food"][0]
    cash = user_client.post("/api/v1/accounts", json={"name": "Cash", "type": "CASH"}).json()
    return food["id"], cash["id"]


def spend_late_november(user_client, food_id, cash_id):
    response = user_client.post(
        "/api/v1/transactions",
        json={"title": "Late dinner", "amount": "30.00", "type": "EXPENSE",
              "categoryId": food_id, "accountId": cash_id, "occurredAt": LATE_NOVEMBER_UTC},
    )
    assert response.status_code == 201


def budget_spent(user_client, food_id, month) -> str:
    budget = user_client.post(
        "/api/v1/budgets", json={"categoryId": food_id, "month": month, "limitAmount": "100"}
    ).json()
    return budget["spent"]


def test_utc_user_counts_it_in_november(user_client, food_and_cash):
    food_id, cash_id = food_and_cash
    spend_late_november(user_client, food_id, cash_id)

    assert budget_spent(user_client, food_id, "2026-11") == "30.00"
    assert budget_spent(user_client, food_id, "2026-12") == "0.00"


def test_karachi_user_counts_it_in_december(user_client, food_and_cash):
    food_id, cash_id = food_and_cash
    user_client.patch(ME, json={"timeZone": "Asia/Karachi"})
    spend_late_november(user_client, food_id, cash_id)

    # The same stored moment, a different month: it was Dec 1 01:00 for this user.
    assert budget_spent(user_client, food_id, "2026-11") == "0.00"
    assert budget_spent(user_client, food_id, "2026-12") == "30.00"
