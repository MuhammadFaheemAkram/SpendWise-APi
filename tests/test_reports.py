"""
Tests for GET /dashboard, /reports/monthly and /reports/trend (Phase 5).

Most tests use November 2026 for owner@example.com (time zone UTC), with
USD accounts. The `book` fixture records transactions quickly.
"""

from datetime import UTC, datetime

import pytest

DASHBOARD = "/api/v1/dashboard"
MONTHLY = "/api/v1/reports/monthly"
TREND = "/api/v1/reports/trend"


@pytest.fixture
def refs(user_client):
    categories = user_client.get("/api/v1/categories").json()
    by_name = {c["name"]: c["id"] for c in categories}
    usd = user_client.post("/api/v1/accounts", json={"name": "Bank", "type": "BANK", "currency": "USD"}).json()
    eur = user_client.post("/api/v1/accounts", json={"name": "Euro", "type": "BANK", "currency": "EUR"}).json()
    by_name["usd"] = usd["id"]
    by_name["eur"] = eur["id"]
    return by_name


@pytest.fixture
def book(user_client, refs):
    """Factory: book("EXPENSE", "Food", "84.20", "2026-11-05T12:00:00Z", title=..., account="usd")."""

    def _book(transaction_type, category, amount, occurred_at=None, title="Item", account="usd") -> dict:
        payload = {
            "title": title,
            "amount": amount,
            "type": transaction_type,
            "categoryId": refs[category],
            "accountId": refs[account],
        }
        if occurred_at is not None:
            payload["occurredAt"] = occurred_at
        response = user_client.post("/api/v1/transactions", json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _book


@pytest.fixture
def november(book):
    """A small, realistic November: 2 incomes, 4 expenses in 3 categories."""
    book("INCOME", "Salary", "5200.00", "2026-11-01T09:00:00Z", title="Salary")
    book("INCOME", "Freelance", "1000.00", "2026-11-03T09:00:00Z", title="Invoice")
    book("EXPENSE", "Bills", "1200.00", "2026-11-02T09:00:00Z", title="Rent")
    book("EXPENSE", "Food", "84.20", "2026-11-05T09:00:00Z", title="Groceries")
    book("EXPENSE", "Food", "15.80", "2026-11-06T09:00:00Z", title="Lunch")
    book("EXPENSE", "Transport", "100.00", "2026-11-07T09:00:00Z", title="Train card")
    # Noise that must NOT be counted in November:
    book("EXPENSE", "Food", "999.00", "2026-10-31T23:59:59Z", title="October")
    book("EXPENSE", "Food", "999.00", "2026-12-01T00:00:00Z", title="December")
    book("EXPENSE", "Food", "999.00", "2026-11-10T09:00:00Z", title="Euro dinner", account="eur")


# --------------------------------------------------------- monthly report


def test_monthly_report_totals(user_client, november):
    report = user_client.get(MONTHLY, params={"month": "2026-11"}).json()

    assert report["month"] == "2026-11"
    assert report["timeZone"] == "UTC"
    assert report["currency"] == "USD"
    assert report["totalIncome"] == "6200.00"
    assert report["totalExpense"] == "1400.00"
    assert report["netBalance"] == "4800.00"
    assert report["transactionCount"] == 6


def test_monthly_report_spending_by_category(user_client, november, refs):
    report = user_client.get(MONTHLY, params={"month": "2026-11"}).json()
    slices = report["spendingByCategory"]

    # Biggest first; Food is 84.20 + 15.80 = 100.00 and ties with Transport -> by name.
    assert [s["categoryName"] for s in slices] == ["Bills", "Food", "Transport"]
    assert [s["amount"] for s in slices] == ["1200.00", "100.00", "100.00"]
    assert [s["percentage"] for s in slices] == [0.8571, 0.0714, 0.0714]
    assert slices[1]["transactionCount"] == 2
    assert slices[1]["categoryId"] == refs["Food"]
    assert slices[1]["colorHex"] == "#2F855A"
    assert report["topSpendingCategory"]["categoryName"] == "Bills"


def test_monthly_report_highest_transaction(user_client, november):
    report = user_client.get(MONTHLY, params={"month": "2026-11"}).json()

    # Any type, like the Android report: the salary is the largest.
    assert report["highestTransaction"]["title"] == "Salary"
    assert report["highestTransaction"]["amount"] == "5200.00"


def test_empty_month_has_zeros_not_errors(user_client, november):
    report = user_client.get(MONTHLY, params={"month": "2026-09"}).json()

    assert report["totalIncome"] == "0.00"
    assert report["totalExpense"] == "0.00"
    assert report["netBalance"] == "0.00"
    assert report["transactionCount"] == 0
    assert report["spendingByCategory"] == []
    assert report["topSpendingCategory"] is None
    assert report["highestTransaction"] is None


def test_report_for_another_currency(user_client, november):
    report = user_client.get(MONTHLY, params={"month": "2026-11", "currency": "eur"}).json()

    assert report["currency"] == "EUR"
    assert report["totalExpense"] == "999.00"  # only the euro dinner
    assert report["totalIncome"] == "0.00"


def test_report_uses_the_users_time_zone(user_client, book):
    book("EXPENSE", "Food", "30.00", "2026-11-30T20:00:00Z")  # Dec 1, 01:00 in Karachi

    utc_november = user_client.get(MONTHLY, params={"month": "2026-11"}).json()["totalExpense"]
    user_client.patch("/api/v1/auth/me", json={"timeZone": "Asia/Karachi"})
    karachi_november = user_client.get(MONTHLY, params={"month": "2026-11"}).json()
    karachi_december = user_client.get(MONTHLY, params={"month": "2026-12"}).json()

    assert utc_november == "30.00"
    assert karachi_november["totalExpense"] == "0.00"
    assert karachi_december["totalExpense"] == "30.00"
    assert karachi_december["timeZone"] == "Asia/Karachi"


def test_other_users_never_see_your_numbers(other_client, november):
    report = other_client.get(MONTHLY, params={"month": "2026-11"}).json()

    assert report["transactionCount"] == 0
    assert report["totalIncome"] == "0.00"


def test_bad_report_parameters_are_422(user_client):
    assert user_client.get(MONTHLY, params={"month": "2026-13"}).status_code == 422
    assert user_client.get(MONTHLY, params={"currency": "EURO"}).status_code == 422


# -------------------------------------------------------------- dashboard


def test_dashboard_summary(user_client, november, refs):
    user_client.post("/api/v1/budgets", json={"categoryId": refs["Food"], "month": "2026-11", "limitAmount": "600"})
    user_client.post("/api/v1/budgets", json={"categoryId": refs["Bills"], "month": "2026-11", "limitAmount": "1450"})

    dashboard = user_client.get(DASHBOARD, params={"month": "2026-11"}).json()

    assert dashboard["totalIncome"] == "6200.00"
    assert dashboard["totalExpense"] == "1400.00"
    assert dashboard["netBalance"] == "4800.00"
    assert dashboard["budgetLimit"] == "2050.00"
    # Food 100 + Bills 1200. Transport (100) has NO budget, so it doesn't count.
    assert dashboard["budgetSpent"] == "1300.00"
    assert dashboard["remainingBudget"] == "750.00"
    assert dashboard["topCategoryName"] == "Bills"
    assert len(dashboard["spendingByCategory"]) == 3


def test_dashboard_recent_transactions(user_client, november):
    dashboard = user_client.get(DASHBOARD, params={"month": "2026-11"}).json()
    recent = dashboard["recentTransactions"]

    assert len(recent) == 5  # 6 USD transactions in November, only the latest 5
    assert [t["title"] for t in recent] == ["Train card", "Lunch", "Groceries", "Invoice", "Rent"]


def test_dashboard_with_no_budgets(user_client, november):
    dashboard = user_client.get(DASHBOARD, params={"month": "2026-11"}).json()

    assert dashboard["budgetLimit"] == "0.00"
    assert dashboard["remainingBudget"] == "0.00"


def test_dashboard_defaults_to_the_current_month(user_client, book):
    book("EXPENSE", "Food", "12.00")  # no occurredAt -> now

    dashboard = user_client.get(DASHBOARD).json()

    assert dashboard["month"] == datetime.now(UTC).strftime("%Y-%m")
    assert dashboard["totalExpense"] == "12.00"


# ------------------------------------------------------------------ trend


def test_trend_fills_empty_months_with_zeros(user_client, book):
    book("INCOME", "Salary", "5000.00", "2026-10-01T09:00:00Z")
    book("EXPENSE", "Food", "200.00", "2026-10-15T09:00:00Z")
    book("EXPENSE", "Food", "50.00", "2026-12-15T09:00:00Z")

    trend = user_client.get(TREND, params={"months": 4, "endMonth": "2026-12"}).json()
    months = trend["months"]

    assert [m["month"] for m in months] == ["2026-09", "2026-10", "2026-11", "2026-12"]
    assert months[0] == {"month": "2026-09", "income": "0.00", "expenses": "0.00", "net": "0.00"}
    assert months[1] == {"month": "2026-10", "income": "5000.00", "expenses": "200.00", "net": "4800.00"}
    assert months[2]["net"] == "0.00"  # November: nothing happened, still shown
    assert months[3]["expenses"] == "50.00"


def test_trend_crosses_the_new_year(user_client, book):
    book("EXPENSE", "Food", "10.00", "2026-12-31T23:00:00Z")
    book("EXPENSE", "Food", "20.00", "2027-01-01T01:00:00Z")

    months = user_client.get(TREND, params={"months": 3, "endMonth": "2027-01"}).json()["months"]

    assert [m["month"] for m in months] == ["2026-11", "2026-12", "2027-01"]
    assert [m["expenses"] for m in months] == ["0.00", "10.00", "20.00"]


def test_trend_buckets_months_in_the_users_time_zone(user_client, book):
    """The GROUP BY month must use local time, not the connection's UTC."""
    book("EXPENSE", "Food", "30.00", "2026-11-30T20:00:00Z")  # Dec 1 in Karachi
    user_client.patch("/api/v1/auth/me", json={"timeZone": "Asia/Karachi"})

    months = user_client.get(TREND, params={"months": 2, "endMonth": "2026-12"}).json()["months"]

    assert [(m["month"], m["expenses"]) for m in months] == [("2026-11", "0.00"), ("2026-12", "30.00")]


def test_trend_months_must_be_1_to_24(user_client):
    assert user_client.get(TREND, params={"months": 0}).status_code == 422
    assert user_client.get(TREND, params={"months": 25}).status_code == 422
    assert len(user_client.get(TREND, params={"months": 24}).json()["months"]) == 24
