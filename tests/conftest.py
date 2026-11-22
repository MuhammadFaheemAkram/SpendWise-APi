"""
Shared test setup (pytest fixtures).

Strategy:
  - tests use a SEPARATE database (TEST_DATABASE_URL), never your real data
  - tables (and enum types) are created once from the models
  - every table is emptied after each test
  - the app's get_db dependency is swapped for one using the test database

PHASE 2 - three clients:
  client        anonymous (no token)           -> for auth tests and 401 checks
  user_client   logged in as owner@example.com -> for normal feature tests
  other_client  logged in as other@example.com -> for "can't see other users' data" tests
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import create_db_engine, get_db
from app.main import app
from app.models import Base

if settings.test_database_url is None:
    raise RuntimeError("Set TEST_DATABASE_URL in .env before running the tests.")

# Phase 6: `with TestClient(app)` runs the app's lifespan, which would start
# the background scheduler, connected to the REAL database (SessionLocal).
# Tests call the generator directly instead, with a fake clock.
settings.recurring_scheduler_enabled = False

# Same engine settings as the app (UTC time zone, pool size).
test_engine = create_db_engine(settings.test_database_url)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

TEST_PASSWORD = "a-long-test-password"


@pytest.fixture(scope="session", autouse=True)
def create_test_tables():
    """Once per test run: fresh tables (and enum types) built from the models."""
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    yield
    Base.metadata.drop_all(test_engine)


@pytest.fixture(autouse=True)
def clean_tables():
    """After EVERY test: remove all rows. CASCADE also empties tables that point to users."""
    yield
    with test_engine.begin() as connection:
        connection.execute(text("TRUNCATE users, categories, accounts, transactions, budgets, recurring_transactions CASCADE"))


def override_get_db():
    """Same as app.core.database.get_db, but connected to the TEST database."""
    with TestSessionLocal() as session:
        yield session


@pytest.fixture
def client():
    """Anonymous client: calls the app in memory, with no Authorization header."""
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def register_and_login(client: TestClient, email: str, full_name: str = "Test User") -> dict:
    """Register a user, log in, and return the header that proves who we are."""
    register = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": TEST_PASSWORD, "fullName": full_name},
    )
    assert register.status_code == 201, register.text

    # Login is FORM data (OAuth2 standard): `data=` sends form fields, `json=` would not work.
    login = client.post("/api/v1/auth/login", data={"username": email, "password": TEST_PASSWORD})
    assert login.status_code == 200, login.text

    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def user_client(client):
    """A client whose every request carries owner@example.com's token."""
    headers = register_and_login(client, "owner@example.com", "Owner")
    with TestClient(app, headers=headers) as test_client:
        yield test_client


@pytest.fixture
def other_client(client):
    """A second, unrelated user - used to prove users can't see each other's data."""
    headers = register_and_login(client, "other@example.com", "Other")
    with TestClient(app, headers=headers) as test_client:
        yield test_client


@pytest.fixture
def make_category(user_client):
    """
    Factory: `category = make_category(name="Gifts")` creates one for owner@example.com.
    The default name is NOT one of the 8 default categories every user already has.
    """

    def _make_category(**overrides) -> dict:
        payload = {"name": "Groceries", "type": "EXPENSE", "iconName": "shopping_cart", "colorHex": "#2f855a"}
        payload.update(overrides)
        response = user_client.post("/api/v1/categories", json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make_category


@pytest.fixture
def make_account(user_client):
    """Factory: `account = make_account(name="Bank")` creates one for owner@example.com."""

    def _make_account(**overrides) -> dict:
        payload = {"name": "Cash", "type": "CASH", "openingBalance": "280.00", "currency": "USD"}
        payload.update(overrides)
        response = user_client.post("/api/v1/accounts", json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make_account
