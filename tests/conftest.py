"""
Shared test setup (pytest fixtures).

Strategy (same as movie-explorer-api):
  - tests use a SEPARATE database (TEST_DATABASE_URL), never your real data
  - tables (and enum types) are created once from the models
  - every table is emptied after each test
  - the app's get_db dependency is swapped for one using the test database
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.models import Base

if settings.test_database_url is None:
    raise RuntimeError("Set TEST_DATABASE_URL in .env before running the tests.")

test_engine = create_engine(settings.test_database_url)
TestSessionLocal = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(scope="session", autouse=True)
def create_test_tables():
    """Once per test run: fresh tables (and enum types) built from the models."""
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    yield
    Base.metadata.drop_all(test_engine)


@pytest.fixture(autouse=True)
def clean_tables():
    """After EVERY test: remove all rows so the next test starts empty."""
    yield
    with test_engine.begin() as connection:
        connection.execute(text("TRUNCATE categories, accounts CASCADE"))


def override_get_db():
    """Same as app.core.database.get_db, but connected to the TEST database."""
    with TestSessionLocal() as session:
        yield session


@pytest.fixture
def client():
    """
    A fake HTTP client that calls the app directly in memory (no real server).
    Usage: response = client.get("/health")
    """
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def make_category(client):
    """Factory: `category = make_category(name="Food")` creates one via the API."""

    def _make_category(**overrides) -> dict:
        payload = {"name": "Food", "type": "EXPENSE", "iconName": "restaurant", "colorHex": "#2f855a"}
        payload.update(overrides)
        response = client.post("/api/v1/categories", json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make_category


@pytest.fixture
def make_account(client):
    """Factory: `account = make_account(name="Bank")` creates one via the API."""

    def _make_account(**overrides) -> dict:
        payload = {"name": "Cash", "type": "CASH", "openingBalance": "280.00", "currency": "USD"}
        payload.update(overrides)
        response = client.post("/api/v1/accounts", json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    return _make_account
