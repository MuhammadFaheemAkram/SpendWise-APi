"""Tests for /api/v1/auth: register, login, the current user, and token checks."""

import uuid
from datetime import timedelta

from sqlalchemy import update

from app.core.security import create_access_token
from app.models import User
from tests.conftest import TEST_PASSWORD, TestSessionLocal, register_and_login

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
ME_URL = "/api/v1/auth/me"


def register(client, email="ali@example.com", password=TEST_PASSWORD, full_name="Ali Khan"):
    return client.post(REGISTER_URL, json={"email": email, "password": password, "fullName": full_name})


def login(client, email="ali@example.com", password=TEST_PASSWORD):
    # Form fields (OAuth2 standard), and the email goes in "username".
    return client.post(LOGIN_URL, data={"username": email, "password": password})


# ------------------------------------------------------------------ register


def test_register_returns_user_without_password(client):
    response = register(client, email="  Ali@Example.COM ")

    assert response.status_code == 201
    body = response.json()
    uuid.UUID(body["id"])
    assert body["email"] == "ali@example.com"  # trimmed and lower-cased
    assert body["fullName"] == "Ali Khan"
    assert body["isActive"] is True
    assert "password" not in body and "hashedPassword" not in body


def test_password_is_stored_as_argon2_hash(client):
    register(client)

    with TestSessionLocal() as db:
        user = db.query(User).filter_by(email="ali@example.com").one()

    assert user.hashed_password != TEST_PASSWORD
    assert user.hashed_password.startswith("$argon2id$")


def test_duplicate_email_is_409_case_insensitive(client):
    register(client, email="ali@example.com")

    response = register(client, email="ALI@example.com")

    assert response.status_code == 409


def test_invalid_email_and_short_password_are_422(client):
    response = register(client, email="not-an-email", password="short")

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    invalid_fields = [error["field"] for error in body["errors"]]
    assert "email" in invalid_fields
    assert "password" in invalid_fields
    # Phase 7: the error never echoes what was sent (FastAPI's default does,
    # which would send the password back).
    assert "short" not in response.text


# --------------------------------------------------------------------- login


def test_login_returns_bearer_token_in_oauth2_format(client):
    register(client)

    response = login(client, email="ALI@example.com")  # email is case-insensitive

    assert response.status_code == 200
    body = response.json()
    # snake_case on purpose: the OAuth2 standard defines these names.
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 60 * 60
    assert body["access_token"].count(".") == 2  # JWT = header.payload.signature


def test_wrong_password_and_unknown_email_get_the_same_401(client):
    register(client)

    wrong_password = login(client, password="wrong-password-123")
    unknown_email = login(client, email="nobody@example.com")

    assert wrong_password.status_code == 401
    assert unknown_email.status_code == 401
    # Same message, so the response doesn't reveal which emails are registered.
    # Same message AND code for both, so nobody can tell which emails exist.
    # (The bodies aren't fully equal: each has its own requestId.)
    for response in [wrong_password, unknown_email]:
        assert response.json()["detail"] == "Incorrect email or password."
        assert response.json()["code"] == "UNAUTHORIZED"
    assert wrong_password.headers["WWW-Authenticate"] == "Bearer"


def test_login_needs_form_data_not_json(client):
    register(client)

    response = client.post(LOGIN_URL, json={"username": "ali@example.com", "password": TEST_PASSWORD})

    assert response.status_code == 422


# ------------------------------------------------------------ current user


def test_me_returns_the_logged_in_user(client):
    headers = register_and_login(client, "ali@example.com", "Ali Khan")

    response = client.get(ME_URL, headers=headers)

    assert response.status_code == 200
    assert response.json()["email"] == "ali@example.com"


def test_missing_token_is_401_with_www_authenticate_header(client):
    response = client.get(ME_URL)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_protected_endpoints_need_a_token(client):
    assert client.get("/api/v1/categories").status_code == 401
    assert client.post("/api/v1/accounts", json={"name": "X", "type": "CASH"}).status_code == 401
    assert client.get("/api/v1/transactions").status_code == 401
    assert client.get("/api/v1/budgets", params={"month": "2026-11"}).status_code == 401
    assert client.get("/api/v1/dashboard").status_code == 401
    assert client.get("/api/v1/reports/monthly").status_code == 401
    assert client.get("/api/v1/reports/trend").status_code == 401
    assert client.get("/api/v1/recurring-transactions").status_code == 401
    assert client.post("/api/v1/recurring-transactions/run").status_code == 401


def test_garbage_and_tampered_tokens_are_401(client):
    headers = register_and_login(client, "ali@example.com")
    token = headers["Authorization"].removeprefix("Bearer ")
    # Change one character of the signature (last part).
    tampered = token[:-2] + ("A" if token[-2] != "A" else "B") + token[-1]

    garbage = client.get(ME_URL, headers={"Authorization": "Bearer not.a.jwt"})
    forged = client.get(ME_URL, headers={"Authorization": f"Bearer {tampered}"})

    assert garbage.status_code == 401
    assert forged.status_code == 401


def test_expired_token_is_401(client):
    headers = register_and_login(client, "ali@example.com")
    user_id = uuid.UUID(client.get(ME_URL, headers=headers).json()["id"])

    expired = create_access_token(user_id, expires_in=timedelta(seconds=-1))
    response = client.get(ME_URL, headers={"Authorization": f"Bearer {expired}"})

    assert response.status_code == 401


def test_token_of_deleted_user_is_401(client):
    # A correctly signed token for a user id that doesn't exist.
    token = create_access_token(uuid.uuid4())

    response = client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_disabled_account_is_403(client):
    headers = register_and_login(client, "ali@example.com")
    with TestSessionLocal() as db:
        db.execute(update(User).where(User.email == "ali@example.com").values(is_active=False))
        db.commit()

    response = client.get(ME_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["detail"] == "This account is disabled."
    assert response.json()["code"] == "FORBIDDEN"
