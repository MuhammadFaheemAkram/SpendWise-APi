"""
Tests for refresh tokens (Phase 8): rotation, reuse detection, expiry, logout.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.security import hash_refresh_token
from app.models import RefreshToken, User
from tests.conftest import TEST_PASSWORD, TestSessionLocal

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"


def login(client, email="ali@example.com") -> dict:
    response = client.post(LOGIN, data={"username": email, "password": TEST_PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()


def refresh(client, refresh_token: str):
    return client.post(REFRESH, json={"refresh_token": refresh_token})


def bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def setup_user(client, email="ali@example.com"):
    response = client.post(REGISTER, json={"email": email, "password": TEST_PASSWORD, "fullName": "Ali"})
    assert response.status_code == 201


def test_login_returns_both_tokens(client):
    setup_user(client)

    tokens = login(client)

    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == 3600
    assert tokens["refresh_expires_in"] == 30 * 24 * 3600
    assert len(tokens["refresh_token"]) >= 60


def test_only_the_hash_is_stored(client):
    setup_user(client)
    tokens = login(client)

    with TestSessionLocal() as db:
        stored = db.scalars(select(RefreshToken)).all()

    assert len(stored) == 1
    assert stored[0].token_hash == hash_refresh_token(tokens["refresh_token"])
    assert stored[0].token_hash != tokens["refresh_token"]


def test_refresh_rotates_the_tokens(client):
    setup_user(client)
    first = login(client)

    response = refresh(client, first["refresh_token"])

    assert response.status_code == 200
    second = response.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert client.get(ME, headers=bearer(second)).status_code == 200  # the new access token works


def test_reusing_an_old_refresh_token_revokes_the_whole_login(client):
    """The classic theft scenario: an attacker replays a token the app already rotated."""
    setup_user(client)
    first = login(client)
    second = refresh(client, first["refresh_token"]).json()

    replay = refresh(client, first["refresh_token"])  # used twice
    after = refresh(client, second["refresh_token"])  # the legitimate newest token

    assert replay.status_code == 401
    assert replay.json()["code"] == "UNAUTHORIZED"
    assert after.status_code == 401  # the whole family is gone: log in again


def test_other_devices_are_not_affected(client):
    setup_user(client)
    phone = login(client)
    tablet = login(client)  # a second login = a second family

    refresh(client, phone["refresh_token"])
    refresh(client, phone["refresh_token"])  # reuse on the phone -> phone family revoked

    assert refresh(client, tablet["refresh_token"]).status_code == 200


def test_unknown_refresh_token_is_401(client):
    response = refresh(client, "not-a-real-token")

    assert response.status_code == 401
    assert response.json()["detail"] == "Your session has ended. Please log in again."


def test_expired_refresh_token_is_401(client):
    setup_user(client)
    tokens = login(client)
    with TestSessionLocal() as db:
        db.execute(update(RefreshToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()

    assert refresh(client, tokens["refresh_token"]).status_code == 401


def test_disabled_user_cannot_refresh(client):
    setup_user(client)
    tokens = login(client)
    with TestSessionLocal() as db:
        db.execute(update(User).values(is_active=False))
        db.commit()

    response = refresh(client, tokens["refresh_token"])

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_logout_revokes_the_refresh_token(client):
    setup_user(client)
    tokens = login(client)
    second = refresh(client, tokens["refresh_token"]).json()

    logout = client.post(LOGOUT, json={"refresh_token": second["refresh_token"]})

    assert logout.status_code == 204
    assert refresh(client, second["refresh_token"]).status_code == 401


def test_logout_with_an_unknown_token_is_still_204(client):
    assert client.post(LOGOUT, json={"refresh_token": "whatever"}).status_code == 204


def test_refresh_body_is_validated(client):
    response = client.post(REFRESH, json={})

    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "refresh_token"


def test_deleting_a_user_deletes_their_tokens(client):
    setup_user(client)
    login(client)
    with TestSessionLocal() as db:
        db.delete(db.scalars(select(User)).one())
        db.commit()
        remaining = db.scalars(select(RefreshToken)).all()

    assert remaining == []
