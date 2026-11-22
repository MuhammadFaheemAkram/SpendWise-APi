"""
Tests for account BALANCES (Phase 4).

    balance = openingBalance + income - expenses

The balance is DERIVED: it is calculated from transactions on every read, so
these tests change transactions and check that the balance follows.
"""

import pytest

ACCOUNTS = "/api/v1/accounts"
TRANSACTIONS = "/api/v1/transactions"


@pytest.fixture
def ids(user_client):
    """Ids of the Food and Salary categories (every new user has them)."""
    categories = user_client.get("/api/v1/categories").json()
    by_name = {c["name"]: c["id"] for c in categories}
    return {"food": by_name["Food"], "salary": by_name["Salary"]}


@pytest.fixture
def add_transaction(user_client, ids):
    """Factory: add_transaction(account_id, "INCOME", "100.00") -> the created transaction."""

    def _add(account_id: str, transaction_type: str, amount: str) -> dict:
        category_id = ids["salary"] if transaction_type == "INCOME" else ids["food"]
        response = user_client.post(
            TRANSACTIONS,
            json={
                "title": f"{transaction_type} {amount}",
                "amount": amount,
                "type": transaction_type,
                "categoryId": category_id,
                "accountId": account_id,
            },
        )
        assert response.status_code == 201, response.text
        return response.json()

    return _add


def get_account(user_client, account_id: str) -> dict:
    response = user_client.get(f"{ACCOUNTS}/{account_id}")
    assert response.status_code == 200
    return response.json()


def test_new_account_balance_is_the_opening_balance(make_account):
    account = make_account(name="Bank", type="BANK", openingBalance="3700")

    # "0.00", not "0": the totals keep 2 decimals like every money value.
    assert account["income"] == "0.00"
    assert account["expenses"] == "0.00"
    assert account["balance"] == "3700.00"


def test_balance_adds_income_and_subtracts_expenses(user_client, make_account, add_transaction):
    bank = make_account(name="Bank", type="BANK", openingBalance="3700")
    add_transaction(bank["id"], "INCOME", "5200.00")
    add_transaction(bank["id"], "EXPENSE", "1200.00")
    add_transaction(bank["id"], "EXPENSE", "0.10")
    add_transaction(bank["id"], "EXPENSE", "0.20")

    account = get_account(user_client, bank["id"])

    assert account["openingBalance"] == "3700.00"  # stored, unchanged
    assert account["income"] == "5200.00"
    assert account["expenses"] == "1200.30"  # exact: no 0.30000000000000004
    assert account["balance"] == "7699.70"  # 3700 + 5200 - 1200.30


def test_list_shows_each_account_with_its_own_totals(user_client, make_account, add_transaction):
    cash = make_account(name="Cash", openingBalance="280")
    bank = make_account(name="Bank", type="BANK", openingBalance="3700")
    make_account(name="Wallet", type="WALLET", openingBalance="300")  # no transactions
    add_transaction(cash["id"], "EXPENSE", "84.20")
    add_transaction(bank["id"], "INCOME", "1000.00")

    accounts = user_client.get(ACCOUNTS).json()
    balances = {a["name"]: a["balance"] for a in accounts}

    # Wallet has no transactions and is STILL listed: that's the LEFT OUTER JOIN.
    assert balances == {"Bank": "4700.00", "Cash": "195.80", "Wallet": "300.00"}
    assert [a["name"] for a in accounts] == ["Bank", "Cash", "Wallet"]  # still sorted by name


def test_balance_follows_edits_and_deletes(user_client, make_account, add_transaction):
    cash = make_account(name="Cash", openingBalance="100")
    bank = make_account(name="Bank", type="BANK", openingBalance="0")
    expense = add_transaction(cash["id"], "EXPENSE", "30.00")

    user_client.patch(f"{TRANSACTIONS}/{expense['id']}", json={"amount": "40.00"})
    after_edit = get_account(user_client, cash["id"])["balance"]

    user_client.patch(f"{TRANSACTIONS}/{expense['id']}", json={"accountId": bank["id"]})
    cash_after_move = get_account(user_client, cash["id"])["balance"]
    bank_after_move = get_account(user_client, bank["id"])["balance"]

    user_client.delete(f"{TRANSACTIONS}/{expense['id']}")
    bank_after_delete = get_account(user_client, bank["id"])["balance"]

    # Nothing was ever "updated" in the accounts table, yet every number is right.
    assert after_edit == "60.00"
    assert cash_after_move == "100.00"
    assert bank_after_move == "-40.00"
    assert bank_after_delete == "0.00"


def test_changing_opening_balance_changes_balance(user_client, make_account, add_transaction):
    cash = make_account(name="Cash", openingBalance="100")
    add_transaction(cash["id"], "EXPENSE", "25.00")

    patched = user_client.patch(f"{ACCOUNTS}/{cash['id']}", json={"openingBalance": "200"})

    assert patched.status_code == 200
    assert patched.json()["openingBalance"] == "200.00"
    assert patched.json()["balance"] == "175.00"


def test_balance_can_go_negative(make_account, add_transaction, user_client):
    """Overspending is real life: the balance is a report, not a rule."""
    wallet = make_account(name="Wallet", type="WALLET", openingBalance="10")
    add_transaction(wallet["id"], "EXPENSE", "25.50")

    assert get_account(user_client, wallet["id"])["balance"] == "-15.50"
