"""
Multi-user isolation: one user must NEVER see or change another user's data.

`user_client` is owner@example.com, `other_client` is other@example.com.
Another user's item answers 404 - exactly like an id that doesn't exist - so
the API doesn't even reveal that the item exists.
"""

CATEGORIES_URL = "/api/v1/categories"
ACCOUNTS_URL = "/api/v1/accounts"


def test_users_only_see_their_own_categories(user_client, other_client, make_category):
    make_category(name="Owner Only")

    owner_names = [c["name"] for c in user_client.get(CATEGORIES_URL).json()]
    other_names = [c["name"] for c in other_client.get(CATEGORIES_URL).json()]

    assert "Owner Only" in owner_names
    assert "Owner Only" not in other_names
    assert len(other_names) == 8  # only their own defaults


def test_other_users_category_is_404_for_read_update_delete(user_client, other_client, make_category):
    category = make_category()
    url = f"{CATEGORIES_URL}/{category['id']}"

    assert other_client.get(url).status_code == 404
    assert other_client.patch(url, json={"name": "Hacked"}).status_code == 404
    assert other_client.delete(url).status_code == 404

    # Still intact for the owner.
    assert user_client.get(url).json()["name"] == category["name"]


def test_both_users_can_use_the_same_names(user_client, other_client):
    # Unique PER USER: each user has their own default "Food", and both may create "Gifts".
    first = user_client.post(CATEGORIES_URL, json={"name": "Gifts", "type": "EXPENSE"})
    second = other_client.post(CATEGORIES_URL, json={"name": "Gifts", "type": "EXPENSE"})
    first_account = user_client.post(ACCOUNTS_URL, json={"name": "Bank", "type": "BANK"})
    second_account = other_client.post(ACCOUNTS_URL, json={"name": "Bank", "type": "BANK"})

    assert first.status_code == second.status_code == 201
    assert first_account.status_code == second_account.status_code == 201


def test_other_users_account_is_hidden(user_client, other_client, make_account):
    account = make_account(name="Savings")
    url = f"{ACCOUNTS_URL}/{account['id']}"

    assert other_client.get(ACCOUNTS_URL).json() == []
    assert other_client.get(url).status_code == 404
    assert other_client.patch(url, json={"openingBalance": "0"}).status_code == 404
    assert other_client.delete(url).status_code == 404
    assert user_client.get(url).json()["openingBalance"] == "280.00"
