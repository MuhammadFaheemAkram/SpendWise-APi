"""
Tests for /api/v1/budgets (Phase 4) and the month helpers.

Main ideas checked here:
  - `spent` is calculated from transactions: EXPENSE only, same category,
    same month (half-open range), same currency
  - one budget per category per month (409)
  - budgets only for your own EXPENSE categories (422)
  - another user's budget is 404
"""

from datetime import date

import pytest

from app.core.months import month_range_utc, next_month, parse_month_key

URL = "/api/v1/budgets"
TRANSACTIONS = "/api/v1/transactions"


@pytest.fixture
def refs(user_client):
    """Category ids plus a USD and a EUR account."""
    categories = user_client.get("/api/v1/categories").json()
    by_name = {c["name"]: c["id"] for c in categories}
    usd = user_client.post("/api/v1/accounts", json={"name": "Cash", "type": "CASH", "currency": "USD"}).json()
    eur = user_client.post("/api/v1/accounts", json={"name": "Euro card", "type": "BANK", "currency": "EUR"}).json()
    return {
        "food": by_name["Food"],
        "transport": by_name["Transport"],
        "shopping": by_name["Shopping"],
        "salary": by_name["Salary"],
        "usd": usd["id"],
        "eur": eur["id"],
    }


@pytest.fixture
def make_budget(user_client, refs):
    """Factory: make_budget(limitAmount="100") -> a Food budget for 2026-11 in USD."""

    def _make(**overrides) -> dict:
        payload = {"categoryId": refs["food"], "month": "2026-11", "limitAmount": "600.00"}
        payload.update(overrides)
        response = user_client.post(URL, json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make


@pytest.fixture
def spend(user_client, refs):
    """Factory: spend("84.20", "2026-11-05T12:00:00Z") -> an EXPENSE in Food, paid in USD."""

    def _spend(amount: str, occurred_at: str, **overrides) -> dict:
        payload = {
            "title": "Purchase",
            "amount": amount,
            "type": "EXPENSE",
            "categoryId": refs["food"],
            "accountId": refs["usd"],
            "occurredAt": occurred_at,
        }
        payload.update(overrides)
        response = user_client.post(TRANSACTIONS, json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _spend


def get_budget(user_client, budget_id: str) -> dict:
    response = user_client.get(f"{URL}/{budget_id}")
    assert response.status_code == 200
    return response.json()


# ------------------------------------------------------------ month helpers


def test_parse_month_key():
    assert parse_month_key("2026-11") == date(2026, 11, 1)
    assert parse_month_key(" 2026-01 ") == date(2026, 1, 1)
    for bad in ["2026-13", "2026-00", "2026-1", "26-11", "2026/11", "2026-11-05", "nov", "1800-01"]:
        with pytest.raises(ValueError):
            parse_month_key(bad)


def test_next_month_rolls_over_the_year():
    assert next_month(date(2026, 11, 1)) == date(2026, 12, 1)
    assert next_month(date(2026, 12, 1)) == date(2027, 1, 1)
    start, end = month_range_utc(date(2026, 12, 1))
    assert start.isoformat() == "2026-12-01T00:00:00+00:00"
    assert end.isoformat() == "2027-01-01T00:00:00+00:00"


# ------------------------------------------------------------------ create


def test_create_budget(make_budget, refs):
    budget = make_budget(limitAmount=600)

    assert budget["categoryId"] == refs["food"]
    assert budget["month"] == "2026-11"  # "YYYY-MM" out, like it went in
    assert budget["limitAmount"] == "600.00"
    assert budget["currency"] == "USD"
    assert budget["spent"] == "0.00"
    assert budget["remaining"] == "600.00"
    assert budget["progress"] == 0.0
    assert budget["isOverBudget"] is False


def test_create_budget_counts_spending_that_already_exists(make_budget, spend):
    spend("150.00", "2026-11-03T09:00:00Z")

    budget = make_budget(limitAmount="600")

    assert budget["spent"] == "150.00"
    assert budget["progress"] == 0.25


@pytest.mark.parametrize("month", ["2026-13", "2026-1", "november", "2026-11-05", "", 202611])
def test_invalid_month_is_422(user_client, refs, month):
    response = user_client.post(URL, json={"categoryId": refs["food"], "month": month, "limitAmount": "10"})

    assert response.status_code == 422


@pytest.mark.parametrize("limit", ["0", "-5", "1.999"])
def test_invalid_limit_is_422(user_client, refs, limit):
    response = user_client.post(URL, json={"categoryId": refs["food"], "month": "2026-11", "limitAmount": limit})

    assert response.status_code == 422


def test_income_category_is_422(user_client, refs):
    response = user_client.post(URL, json={"categoryId": refs["salary"], "month": "2026-11", "limitAmount": "10"})

    assert response.status_code == 422
    assert response.json()["detail"] == "Budgets are for spending: 'Salary' is an INCOME category."


def test_unknown_or_other_users_category_is_422(user_client, other_client):
    others_food = [c for c in other_client.get("/api/v1/categories").json() if c["name"] == "Food"][0]

    response = user_client.post(URL, json={"categoryId": others_food["id"], "month": "2026-11", "limitAmount": "10"})

    assert response.status_code == 422
    assert response.json()["detail"] == f"Category {others_food['id']} was not found."


def test_one_budget_per_category_per_month(user_client, make_budget, refs):
    make_budget(month="2026-11")

    duplicate = user_client.post(URL, json={"categoryId": refs["food"], "month": "2026-11", "limitAmount": "10"})
    next_month_ok = user_client.post(URL, json={"categoryId": refs["food"], "month": "2026-12", "limitAmount": "10"})

    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "You already have a budget for 'Food' in 2026-11."
    assert next_month_ok.status_code == 201


# ------------------------------------------------------------------- spent


def test_spent_counts_only_this_months_expenses_in_this_category(user_client, make_budget, spend, refs):
    spend("100.00", "2026-11-01T00:00:00Z")  # first moment of November: counted
    spend("50.00", "2026-11-30T23:59:59Z")  # last second of November: counted
    spend("999.00", "2026-12-01T00:00:00Z")  # first moment of December: NOT counted
    spend("999.00", "2026-10-31T23:59:59Z")  # October: NOT counted
    spend("999.00", "2026-11-10T12:00:00Z", categoryId=refs["transport"])  # other category
    user_client.post(  # income is never "spent" (and can't use Food anyway)
        TRANSACTIONS,
        json={"title": "Pay", "amount": "999", "type": "INCOME", "categoryId": refs["salary"],
              "accountId": refs["usd"], "occurredAt": "2026-11-10T12:00:00Z"},
    )

    budget = make_budget(limitAmount="600")

    assert budget["spent"] == "150.00"
    assert budget["remaining"] == "450.00"
    assert budget["progress"] == 0.25


def test_spent_counts_only_the_budgets_currency(make_budget, spend, refs):
    spend("100.00", "2026-11-05T12:00:00Z")  # USD account
    spend("40.00", "2026-11-06T12:00:00Z", accountId=refs["eur"])  # EUR account

    budget = make_budget(limitAmount="500")

    assert budget["spent"] == "100.00"  # 40 EUR is NOT added as if it were 40 USD


def test_eur_budget_counts_eur_spending(make_budget, spend, refs):
    spend("100.00", "2026-11-05T12:00:00Z")  # USD account
    spend("40.00", "2026-11-06T12:00:00Z", accountId=refs["eur"])

    budget = make_budget(currency="eur", limitAmount="80")

    assert budget["currency"] == "EUR"  # normalized like account currencies
    assert budget["spent"] == "40.00"
    assert budget["progress"] == 0.5


def test_spent_is_live(user_client, make_budget, spend):
    budget = make_budget(limitAmount="100")

    purchase = spend("30.00", "2026-11-05T12:00:00Z")
    after_add = get_budget(user_client, budget["id"])

    spend("90.00", "2026-11-06T12:00:00Z")
    over = get_budget(user_client, budget["id"])

    user_client.delete(f"{TRANSACTIONS}/{purchase['id']}")
    after_delete = get_budget(user_client, budget["id"])

    assert after_add["spent"] == "30.00"
    assert over["spent"] == "120.00"
    assert over["remaining"] == "-20.00"
    assert over["progress"] == 1.2
    assert over["isOverBudget"] is True
    assert after_delete["spent"] == "90.00"
    assert after_delete["isOverBudget"] is False


# -------------------------------------------------------------------- list


def test_list_shows_one_month_most_used_first(user_client, make_budget, spend, refs):
    make_budget(categoryId=refs["food"], limitAmount="100")  # 10 % used
    make_budget(categoryId=refs["transport"], limitAmount="100")  # 80 % used
    make_budget(categoryId=refs["shopping"], limitAmount="100")  # unused
    make_budget(categoryId=refs["food"], month="2026-12", limitAmount="100")  # other month
    spend("10.00", "2026-11-05T12:00:00Z")
    spend("80.00", "2026-11-05T12:00:00Z", categoryId=refs["transport"])

    response = user_client.get(URL, params={"month": "2026-11"})

    assert response.status_code == 200
    budgets = response.json()
    assert [b["categoryId"] for b in budgets] == [refs["transport"], refs["food"], refs["shopping"]]
    assert [b["spent"] for b in budgets] == ["80.00", "10.00", "0.00"]


def test_list_needs_a_valid_month(user_client):
    assert user_client.get(URL).status_code == 422
    assert user_client.get(URL, params={"month": "2026-13"}).status_code == 422
    assert user_client.get(URL, params={"month": "2026-12"}).json() == []


# ------------------------------------------------------------------- update


def test_patch_budget(user_client, make_budget, spend):
    budget = make_budget(limitAmount="100")
    spend("50.00", "2026-11-05T12:00:00Z")

    response = user_client.patch(f"{URL}/{budget['id']}", json={"limitAmount": "200"})

    assert response.status_code == 200
    assert response.json()["limitAmount"] == "200.00"
    assert response.json()["progress"] == 0.25  # recalculated against the new limit


def test_patch_to_a_taken_month_is_409(user_client, make_budget):
    make_budget(month="2026-12")
    november = make_budget(month="2026-11")

    response = user_client.patch(f"{URL}/{november['id']}", json={"month": "2026-12"})

    assert response.status_code == 409


def test_patch_rejects_income_category_and_read_only_fields(user_client, make_budget, refs):
    budget = make_budget()

    income = user_client.patch(f"{URL}/{budget['id']}", json={"categoryId": refs["salary"]})
    read_only = user_client.patch(f"{URL}/{budget['id']}", json={"spent": "0"})

    assert income.status_code == 422
    assert read_only.status_code == 422  # extra="forbid": `spent` is calculated, not editable


def test_patch_category_moves_the_budget(user_client, make_budget, spend, refs):
    budget = make_budget(limitAmount="100")
    spend("40.00", "2026-11-05T12:00:00Z", categoryId=refs["transport"])

    response = user_client.patch(f"{URL}/{budget['id']}", json={"categoryId": refs["transport"]})

    assert response.status_code == 200
    assert response.json()["spent"] == "40.00"  # now counts Transport spending


# --------------------------------------------------------- delete / owners


def test_delete_budget(user_client, make_budget):
    budget = make_budget()

    deleted = user_client.delete(f"{URL}/{budget['id']}")
    missing = user_client.get(f"{URL}/{budget['id']}")

    assert deleted.status_code == 204
    assert missing.status_code == 404


def test_other_users_budget_is_404(user_client, other_client, make_budget):
    budget = make_budget()

    assert other_client.get(f"{URL}/{budget['id']}").status_code == 404
    assert other_client.patch(f"{URL}/{budget['id']}", json={"limitAmount": "1"}).status_code == 404
    assert other_client.delete(f"{URL}/{budget['id']}").status_code == 404
    assert other_client.get(URL, params={"month": "2026-11"}).json() == []
    assert get_budget(user_client, budget["id"])["limitAmount"] == "600.00"  # untouched


def test_deleting_a_category_deletes_its_budgets(user_client, make_category):
    category = make_category(name="Hobbies", type="EXPENSE")
    budget = user_client.post(URL, json={"categoryId": category["id"], "month": "2026-11", "limitAmount": "50"}).json()

    deleted = user_client.delete(f"/api/v1/categories/{category['id']}")

    assert deleted.status_code == 204  # a budget doesn't block it (ON DELETE CASCADE) ...
    assert user_client.get(f"{URL}/{budget['id']}").status_code == 404  # ... it goes with it
