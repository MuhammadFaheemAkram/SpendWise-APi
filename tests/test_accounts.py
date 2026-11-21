"""Tests for /api/v1/accounts, with a focus on exact money handling."""

import uuid

URL = "/api/v1/accounts"


def test_create_account_returns_money_as_exact_string(client, make_account):
    account = make_account(name="Bank", type="BANK", openingBalance="3700")

    uuid.UUID(account["id"])
    assert account["type"] == "BANK"
    # Decimal is serialized as a STRING with exactly 2 decimals (NUMERIC(12,2)).
    assert account["openingBalance"] == "3700.00"
    assert account["currency"] == "USD"


def test_money_stays_exact(client, make_account):
    # 0.1 + 0.2 is 0.30000000000000004 as a float; NUMERIC keeps it exact.
    account = make_account(openingBalance="0.10")

    response = client.patch(f"{URL}/{account['id']}", json={"openingBalance": "0.30"})

    assert response.json()["openingBalance"] == "0.30"


def test_number_input_is_accepted(client, make_account):
    account = make_account(openingBalance=12.5)

    assert account["openingBalance"] == "12.50"


def test_invalid_money_returns_422(client):
    too_many_decimals = client.post(URL, json={"name": "A", "type": "CASH", "openingBalance": "1.999"})
    negative = client.post(URL, json={"name": "B", "type": "CASH", "openingBalance": "-5"})
    too_large = client.post(URL, json={"name": "C", "type": "CASH", "openingBalance": "12345678901.00"})

    assert too_many_decimals.status_code == 422
    assert negative.status_code == 422
    assert too_large.status_code == 422


def test_currency_is_normalized_and_validated(client, make_account):
    account = make_account(currency=" eur ")
    invalid = client.post(URL, json={"name": "X", "type": "CASH", "currency": "EURO"})

    assert account["currency"] == "EUR"
    assert invalid.status_code == 422


def test_duplicate_account_name_is_409(client, make_account):
    make_account(name="Cash")

    response = client.post(URL, json={"name": "cash", "type": "WALLET"})

    assert response.status_code == 409


def test_list_accounts_sorted_by_name(client, make_account):
    make_account(name="Wallet", type="WALLET")
    make_account(name="Bank", type="BANK")
    make_account(name="Cash", type="CASH")

    accounts = client.get(URL).json()

    assert [a["name"] for a in accounts] == ["Bank", "Cash", "Wallet"]


def test_patch_and_delete_account(client, make_account):
    account = make_account(name="Cash", type="CASH")

    patched = client.patch(f"{URL}/{account['id']}", json={"name": "Pocket", "type": "WALLET"})
    deleted = client.delete(f"{URL}/{account['id']}")
    missing = client.get(f"{URL}/{account['id']}")

    assert patched.status_code == 200
    assert patched.json()["name"] == "Pocket"
    assert patched.json()["type"] == "WALLET"
    assert patched.json()["openingBalance"] == "280.00"  # unchanged
    assert deleted.status_code == 204
    assert missing.status_code == 404


def test_unknown_account_is_404(client):
    response = client.get(f"{URL}/{uuid.uuid4()}")

    assert response.status_code == 404
    assert "was not found" in response.json()["detail"]
