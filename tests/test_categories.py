"""
Tests for /api/v1/categories (as the logged-in owner@example.com).

Since Phase 2 every new user starts with 8 default categories
(6 EXPENSE + 2 INCOME), so some expectations include them.

Run:  pytest            (all)
      pytest -v         (with test names)
      pytest tests/test_categories.py

Every test follows Arrange -> Act -> Assert.
"""

import uuid

URL = "/api/v1/categories"


def test_health_check_needs_no_login(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_new_user_has_default_categories(user_client):
    categories = user_client.get(URL).json()

    names = [c["name"] for c in categories]
    assert len(categories) == 8
    assert "Food" in names and "Salary" in names
    assert all(c["isDefault"] for c in categories)


def test_create_category_returns_uuid_and_camel_case(user_client, make_category):
    category = make_category()

    uuid.UUID(category["id"])  # raises ValueError if it isn't a valid UUID
    assert category["name"] == "Groceries"
    assert category["type"] == "EXPENSE"
    assert category["iconName"] == "shopping_cart"
    assert category["colorHex"] == "#2F855A"  # normalized to upper case
    assert category["isDefault"] is False  # only registration creates defaults


def test_create_uses_default_icon_and_color(user_client):
    response = user_client.post(URL, json={"name": "Gifts", "type": "EXPENSE"})

    assert response.status_code == 201
    assert response.json()["iconName"] == "category"
    assert response.json()["colorHex"] == "#718096"


def test_duplicate_of_default_category_is_409_case_insensitive(user_client):
    # "Food" (EXPENSE) is one of the user's default categories.
    response = user_client.post(URL, json={"name": "  food ", "type": "EXPENSE"})

    assert response.status_code == 409
    assert "already have" in response.json()["detail"]


def test_same_name_different_type_is_allowed(user_client, make_category):
    make_category(name="Gifts", type="EXPENSE")
    make_category(name="Gifts", type="INCOME")  # no error = pass


def test_invalid_values_return_422(user_client):
    response = user_client.post(URL, json={"name": "   ", "type": "SPENDING", "colorHex": "green"})

    assert response.status_code == 422
    invalid_fields = []
    for error in response.json()["detail"]:
        invalid_fields.append(error["loc"][-1])
    assert "name" in invalid_fields
    assert "type" in invalid_fields
    assert "colorHex" in invalid_fields


def test_list_is_sorted_and_filterable_by_type(user_client, make_category):
    make_category(name="Bonus", type="INCOME")

    everything = user_client.get(URL).json()
    income_only = user_client.get(URL, params={"type": "INCOME"}).json()

    # Sorted by type (enum order: INCOME first), then by name.
    assert [c["name"] for c in income_only] == ["Bonus", "Freelance", "Salary"]
    assert [c["type"] for c in everything[:3]] == ["INCOME", "INCOME", "INCOME"]
    assert everything[3]["name"] == "Bills"  # first EXPENSE alphabetically


def test_get_unknown_id_is_404_and_bad_id_is_422(user_client):
    unknown = user_client.get(f"{URL}/{uuid.uuid4()}")
    not_a_uuid = user_client.get(f"{URL}/123")

    assert unknown.status_code == 404
    assert not_a_uuid.status_code == 422


def test_patch_updates_only_sent_fields(user_client, make_category):
    category = make_category(name="Groceries", colorHex="#2F855A")

    response = user_client.patch(f"{URL}/{category['id']}", json={"name": "Supermarket"})

    assert response.status_code == 200
    assert response.json()["name"] == "Supermarket"
    assert response.json()["colorHex"] == "#2F855A"  # unchanged


def test_patch_cannot_change_type(user_client, make_category):
    category = make_category(type="EXPENSE")

    response = user_client.patch(f"{URL}/{category['id']}", json={"type": "INCOME"})

    assert response.status_code == 422  # "type" is an unknown (forbidden) field for updates


def test_patch_to_existing_name_is_409(user_client, make_category):
    category = make_category(name="Groceries")

    response = user_client.patch(f"{URL}/{category['id']}", json={"name": "FOOD"})  # a default category

    assert response.status_code == 409


def test_delete_category(user_client, make_category):
    category = make_category()

    delete_response = user_client.delete(f"{URL}/{category['id']}")
    get_response = user_client.get(f"{URL}/{category['id']}")

    assert delete_response.status_code == 204
    assert get_response.status_code == 404
