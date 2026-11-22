"""
Tests for /api/v1/transactions, plus the "in use" rules on categories/accounts.

All requests are made as owner@example.com (`user_client`), who starts with
the 8 default categories. The `refs` fixture gives the ids the tests need.
"""

import uuid

import pytest
from sqlalchemy import delete, func, select

from app.models import Category, Transaction, User
from tests.conftest import TestSessionLocal

URL = "/api/v1/transactions"


@pytest.fixture
def refs(user_client):
    """Ids of the user's Food (EXPENSE) and Salary (INCOME) categories and two accounts."""
    categories = user_client.get("/api/v1/categories").json()
    by_name = {c["name"]: c["id"] for c in categories}
    cash = user_client.post("/api/v1/accounts", json={"name": "Cash", "type": "CASH"}).json()
    bank = user_client.post("/api/v1/accounts", json={"name": "Bank", "type": "BANK", "currency": "USD"}).json()
    return {
        "food": by_name["Food"],
        "salary": by_name["Salary"],
        "transport": by_name["Transport"],
        "cash": cash["id"],
        "bank": bank["id"],
    }


@pytest.fixture
def make_transaction(user_client, refs):
    """Factory: `make_transaction(title="Coffee", amount="3.50")` - an EXPENSE in Food / Cash."""

    def _make(**overrides) -> dict:
        payload = {
            "title": "Grocery market",
            "amount": "84.20",
            "type": "EXPENSE",
            "categoryId": refs["food"],
            "accountId": refs["cash"],
            "occurredAt": "2026-11-05T12:00:00Z",
        }
        payload.update(overrides)
        response = user_client.post(URL, json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make


def titles(response) -> list[str]:
    return [item["title"] for item in response.json()["items"]]


# ------------------------------------------------------------------- create


def test_create_transaction(user_client, refs, make_transaction):
    transaction = make_transaction(note="  weekly shop  ")

    uuid.UUID(transaction["id"])
    assert transaction["amount"] == "84.20"
    assert transaction["type"] == "EXPENSE"
    assert transaction["categoryId"] == refs["food"]
    assert transaction["accountId"] == refs["cash"]
    assert transaction["currency"] == "USD"  # from the account
    # Always answered in UTC ("Z"), whatever time zone the server machine is in.
    assert transaction["occurredAt"] == "2026-11-05T12:00:00Z"
    assert transaction["note"] == "weekly shop"  # trimmed


def test_occurred_at_defaults_to_now_and_blank_note_is_null(user_client, refs):
    response = user_client.post(
        URL,
        json={"title": "Bus", "amount": "2", "type": "EXPENSE", "categoryId": refs["transport"], "accountId": refs["cash"], "note": "   "},
    )

    assert response.status_code == 201
    assert response.json()["occurredAt"] is not None
    assert response.json()["note"] is None


def test_invalid_fields_are_422(user_client, refs):
    response = user_client.post(
        URL,
        json={
            "title": "A",  # too short (min 2)
            "amount": "0",  # must be > 0
            "type": "EXPENSE",
            "categoryId": refs["food"],
            "accountId": refs["cash"],
            "occurredAt": "2026-11-05T12:00:00",  # no time zone
        },
    )

    assert response.status_code == 422
    invalid_fields = [error["field"] for error in response.json()["errors"]]
    assert {"title", "amount", "occurredAt"} <= set(invalid_fields)


def test_type_must_match_category(user_client, refs):
    response = user_client.post(
        URL,
        json={"title": "Coffee", "amount": "3.50", "type": "EXPENSE", "categoryId": refs["salary"], "accountId": refs["cash"]},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "An EXPENSE transaction can't use the INCOME category 'Salary'."
    assert response.json()["code"] == "BUSINESS_RULE"


def test_unknown_category_or_account_is_422(user_client, refs):
    unknown_category = user_client.post(
        URL, json={"title": "X1", "amount": "1", "type": "EXPENSE", "categoryId": str(uuid.uuid4()), "accountId": refs["cash"]}
    )
    unknown_account = user_client.post(
        URL, json={"title": "X2", "amount": "1", "type": "EXPENSE", "categoryId": refs["food"], "accountId": str(uuid.uuid4())}
    )

    assert unknown_category.status_code == 422
    assert "Category" in unknown_category.json()["detail"]
    assert unknown_account.status_code == 422
    assert "Account" in unknown_account.json()["detail"]


def test_cannot_use_another_users_category_or_account(user_client, other_client, refs):
    # other@example.com tries to file a transaction under owner's Food / Cash.
    other_category = other_client.get("/api/v1/categories").json()[0]["id"]

    with_owners_category = other_client.post(
        URL, json={"title": "Sneaky", "amount": "1", "type": "EXPENSE", "categoryId": refs["food"], "accountId": refs["cash"]}
    )
    with_owners_account = other_client.post(
        URL, json={"title": "Sneaky", "amount": "1", "type": "INCOME", "categoryId": other_category, "accountId": refs["cash"]}
    )

    assert with_owners_category.status_code == 422
    assert with_owners_account.status_code == 422


# -------------------------------------------------------- read / update / delete


def test_get_patch_and_delete(user_client, refs, make_transaction):
    transaction = make_transaction(note="old note")
    url = f"{URL}/{transaction['id']}"

    patched = user_client.patch(url, json={"amount": "90.00", "accountId": refs["bank"], "note": None})
    fetched = user_client.get(url)
    deleted = user_client.delete(url)

    assert patched.status_code == 200
    assert patched.json()["amount"] == "90.00"
    assert patched.json()["accountId"] == refs["bank"]
    assert patched.json()["note"] is None  # explicit null clears the note
    assert patched.json()["title"] == "Grocery market"  # unchanged
    assert fetched.json()["amount"] == "90.00"
    assert deleted.status_code == 204
    assert user_client.get(url).status_code == 404


def test_patch_rechecks_type_and_category_together(user_client, refs, make_transaction):
    transaction = make_transaction()  # EXPENSE in Food
    url = f"{URL}/{transaction['id']}"

    only_type = user_client.patch(url, json={"type": "INCOME"})  # INCOME in Food -> mismatch
    only_category = user_client.patch(url, json={"categoryId": refs["salary"]})  # EXPENSE in Salary -> mismatch
    both = user_client.patch(url, json={"type": "INCOME", "categoryId": refs["salary"]})  # consistent

    assert only_type.status_code == 422
    assert only_category.status_code == 422
    assert both.status_code == 200
    assert both.json()["type"] == "INCOME"


def test_patch_rejects_unknown_fields(user_client, make_transaction):
    transaction = make_transaction()

    response = user_client.patch(f"{URL}/{transaction['id']}", json={"ammount": "1"})

    assert response.status_code == 422


def test_other_user_cannot_see_or_change_transactions(user_client, other_client, make_transaction):
    transaction = make_transaction()
    url = f"{URL}/{transaction['id']}"

    assert other_client.get(URL).json()["total"] == 0
    assert other_client.get(url).status_code == 404
    assert other_client.patch(url, json={"amount": "1"}).status_code == 404
    assert other_client.delete(url).status_code == 404
    assert user_client.get(url).status_code == 200


# ------------------------------------------------------------ list features


def test_pagination_and_default_sort_newest_first(user_client, make_transaction):
    make_transaction(title="Day 1", occurredAt="2026-11-01T10:00:00Z")
    make_transaction(title="Day 3", occurredAt="2026-11-03T10:00:00Z")
    make_transaction(title="Day 2", occurredAt="2026-11-02T10:00:00Z")

    first_page = user_client.get(URL, params={"limit": 2})
    second_page = user_client.get(URL, params={"limit": 2, "offset": 2})

    assert first_page.json()["total"] == 3
    assert titles(first_page) == ["Day 3", "Day 2"]
    assert titles(second_page) == ["Day 1"]


def test_sort_options(user_client, make_transaction):
    make_transaction(title="Small", amount="5.00", occurredAt="2026-11-02T10:00:00Z")
    make_transaction(title="Large", amount="500.00", occurredAt="2026-11-01T10:00:00Z")
    make_transaction(title="Medium", amount="50.00", occurredAt="2026-11-03T10:00:00Z")

    assert titles(user_client.get(URL, params={"sort": "OLDEST"})) == ["Large", "Small", "Medium"]
    assert titles(user_client.get(URL, params={"sort": "HIGHEST_AMOUNT"})) == ["Large", "Medium", "Small"]
    assert titles(user_client.get(URL, params={"sort": "LOWEST_AMOUNT"})) == ["Small", "Medium", "Large"]
    assert user_client.get(URL, params={"sort": "title"}).status_code == 422  # not on the whitelist


def test_filter_by_type_category_and_account(user_client, refs, make_transaction):
    make_transaction(title="Groceries")
    make_transaction(title="Taxi", categoryId=refs["transport"], accountId=refs["bank"])
    make_transaction(title="Pay", type="INCOME", categoryId=refs["salary"], accountId=refs["bank"])

    assert titles(user_client.get(URL, params={"type": "INCOME"})) == ["Pay"]
    assert titles(user_client.get(URL, params={"categoryId": refs["transport"]})) == ["Taxi"]
    assert sorted(titles(user_client.get(URL, params={"accountId": refs["bank"]}))) == ["Pay", "Taxi"]
    assert titles(user_client.get(URL, params={"type": "EXPENSE", "accountId": refs["bank"]})) == ["Taxi"]


def test_times_are_returned_in_utc(user_client, make_transaction):
    # 17:00 in Pakistan (+05:00) is the same moment as 12:00 UTC.
    transaction = make_transaction(occurredAt="2026-11-05T17:00:00+05:00")

    assert transaction["occurredAt"] == "2026-11-05T12:00:00Z"
    assert transaction["createdAt"].endswith("Z")


def test_date_range_is_half_open(user_client, make_transaction):
    make_transaction(title="Oct 31 23:59", occurredAt="2026-10-31T23:59:59Z")
    make_transaction(title="Nov 1 00:00", occurredAt="2026-11-01T00:00:00Z")
    make_transaction(title="Nov 30", occurredAt="2026-11-30T18:00:00Z")
    make_transaction(title="Dec 1 00:00", occurredAt="2026-12-01T00:00:00Z")

    november = user_client.get(URL, params={"dateFrom": "2026-11-01T00:00:00Z", "dateTo": "2026-12-01T00:00:00Z"})

    # dateFrom included, dateTo excluded: exactly November.
    assert sorted(titles(november)) == ["Nov 1 00:00", "Nov 30"]


def test_invalid_date_range_and_limit_are_422(user_client):
    backwards = user_client.get(URL, params={"dateFrom": "2026-12-01T00:00:00Z", "dateTo": "2026-11-01T00:00:00Z"})
    naive = user_client.get(URL, params={"dateFrom": "2026-11-01T00:00:00"})
    too_many = user_client.get(URL, params={"limit": 101})

    assert backwards.status_code == 422
    assert naive.status_code == 422
    assert too_many.status_code == 422


def test_search_title_and_note_case_insensitive(user_client, make_transaction):
    make_transaction(title="Coffee beans")
    make_transaction(title="Lunch", note="coffee with team")
    make_transaction(title="Taxi")

    assert sorted(titles(user_client.get(URL, params={"search": "COFFEE"}))) == ["Coffee beans", "Lunch"]


def test_search_treats_percent_and_underscore_literally(user_client, make_transaction):
    make_transaction(title="50% off sale")
    make_transaction(title="500 shares")
    make_transaction(title="file_name")
    make_transaction(title="filename")

    # Unescaped, "50%" would also match "500 shares" and "file_" would match "filename".
    assert titles(user_client.get(URL, params={"search": "50%"})) == ["50% off sale"]
    assert titles(user_client.get(URL, params={"search": "file_"})) == ["file_name"]


# ---------------------------------------------- "in use" rules (Phase 3 additions)


def test_category_in_use_cannot_be_deleted(user_client, refs, make_transaction):
    transaction = make_transaction()
    category_url = f"/api/v1/categories/{refs['food']}"

    blocked = user_client.delete(category_url)
    user_client.delete(f"{URL}/{transaction['id']}")
    allowed = user_client.delete(category_url)

    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "Category 'Food' is used by 1 transaction(s). Move or delete them first."
    assert allowed.status_code == 204


def test_account_in_use_cannot_be_deleted(user_client, refs, make_transaction):
    make_transaction()
    make_transaction(title="Second")

    response = user_client.delete(f"/api/v1/accounts/{refs['cash']}")

    assert response.status_code == 409
    assert "used by 2 transaction(s)" in response.json()["detail"]


def test_account_currency_is_locked_once_used(user_client, refs, make_transaction):
    unused = user_client.patch(f"/api/v1/accounts/{refs['bank']}", json={"currency": "EUR"})
    make_transaction()  # uses Cash
    locked = user_client.patch(f"/api/v1/accounts/{refs['cash']}", json={"currency": "EUR"})
    rename = user_client.patch(f"/api/v1/accounts/{refs['cash']}", json={"name": "Pocket money"})

    assert unused.status_code == 200
    assert locked.status_code == 409
    assert rename.status_code == 200  # other fields can still change


def test_database_also_refuses_deleting_a_used_category(user_client, refs, make_transaction):
    """The foreign key is the safety net even if the service check were skipped."""
    make_transaction()

    with TestSessionLocal() as db:
        with pytest.raises(Exception) as error:
            db.execute(delete(Category).where(Category.id == uuid.UUID(refs["food"])))
            db.commit()
        db.rollback()

    assert "foreign key" in str(error.value).lower()


def test_deleting_a_user_deletes_everything_they_own(user_client, make_transaction):
    """
    Why the category/account foreign keys use NO ACTION, not RESTRICT: deleting
    the user cascades to categories AND transactions in one statement. NO ACTION
    checks at the END of the statement (transactions are gone by then), so this
    works. With RESTRICT it would fail.
    """
    make_transaction()

    with TestSessionLocal() as db:
        db.execute(delete(User).where(User.email == "owner@example.com"))
        db.commit()
        remaining = db.scalar(select(func.count(Transaction.id)))

    assert remaining == 0
