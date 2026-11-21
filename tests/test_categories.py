"""
Tests for /api/v1/categories.

Run:  pytest            (all)
      pytest -v         (with test names)
      pytest tests/test_categories.py

Every test follows Arrange -> Act -> Assert.
"""

import uuid

URL = "/api/v1/categories"


def test_health_check(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_create_category_returns_uuid_and_camel_case(client, make_category):
    category = make_category()

    uuid.UUID(category["id"])  # raises ValueError if it isn't a valid UUID
    assert category["name"] == "Food"
    assert category["type"] == "EXPENSE"
    assert category["iconName"] == "restaurant"
    assert category["colorHex"] == "#2F855A"  # normalized to upper case
    assert category["isDefault"] is False  # only the seed script creates defaults


def test_create_uses_default_icon_and_color(client):
    response = client.post(URL, json={"name": "Gifts", "type": "EXPENSE"})

    assert response.status_code == 201
    assert response.json()["iconName"] == "category"
    assert response.json()["colorHex"] == "#718096"


def test_duplicate_name_same_type_is_409_case_insensitive(client, make_category):
    make_category(name="Food", type="EXPENSE")

    response = client.post(URL, json={"name": "  food ", "type": "EXPENSE"})

    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


def test_same_name_different_type_is_allowed(client, make_category):
    make_category(name="Gifts", type="EXPENSE")
    make_category(name="Gifts", type="INCOME")  # no error = pass


def test_invalid_values_return_422(client):
    response = client.post(URL, json={"name": "   ", "type": "SPENDING", "colorHex": "green"})

    assert response.status_code == 422
    invalid_fields = []
    for error in response.json()["detail"]:
        invalid_fields.append(error["loc"][-1])
    assert "name" in invalid_fields
    assert "type" in invalid_fields
    assert "colorHex" in invalid_fields


def test_list_is_sorted_and_filterable_by_type(client, make_category):
    make_category(name="Transport", type="EXPENSE")
    make_category(name="Salary", type="INCOME")
    make_category(name="Bills", type="EXPENSE")

    everything = client.get(URL).json()
    income_only = client.get(URL, params={"type": "INCOME"}).json()

    # Sorted by type (enum order: INCOME, EXPENSE), then by name.
    assert [c["name"] for c in everything] == ["Salary", "Bills", "Transport"]
    assert [c["name"] for c in income_only] == ["Salary"]


def test_get_unknown_id_is_404_and_bad_id_is_422(client):
    unknown = client.get(f"{URL}/{uuid.uuid4()}")
    not_a_uuid = client.get(f"{URL}/123")

    assert unknown.status_code == 404
    assert not_a_uuid.status_code == 422


def test_patch_updates_only_sent_fields(client, make_category):
    category = make_category(name="Food", colorHex="#2F855A")

    response = client.patch(f"{URL}/{category['id']}", json={"name": "Groceries"})

    assert response.status_code == 200
    assert response.json()["name"] == "Groceries"
    assert response.json()["colorHex"] == "#2F855A"  # unchanged


def test_patch_cannot_change_type(client, make_category):
    category = make_category(type="EXPENSE")

    response = client.patch(f"{URL}/{category['id']}", json={"type": "INCOME"})

    assert response.status_code == 422  # "type" is an unknown (forbidden) field for updates


def test_patch_to_existing_name_is_409(client, make_category):
    make_category(name="Food")
    other = make_category(name="Bills")

    response = client.patch(f"{URL}/{other['id']}", json={"name": "FOOD"})

    assert response.status_code == 409


def test_delete_category(client, make_category):
    category = make_category()

    delete_response = client.delete(f"{URL}/{category['id']}")
    get_response = client.get(f"{URL}/{category['id']}")

    assert delete_response.status_code == 204
    assert get_response.status_code == 404
