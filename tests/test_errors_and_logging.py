"""
Tests for the error format, request ids and logging (Phase 7).
"""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.logging import JsonFormatter, RequestIdFilter, request_id_var
from app.main import app
from tests.conftest import override_get_db


def assert_error_shape(response, status_code: int, code: str) -> dict:
    body = response.json()
    assert response.status_code == status_code
    assert body["code"] == code
    assert isinstance(body["detail"], str)
    assert body["requestId"] == response.headers["X-Request-ID"]  # same id in body and header
    return body


# -------------------------------------------------------- one error shape


def test_our_errors(user_client):
    response = user_client.get("/api/v1/accounts/00000000-0000-0000-0000-000000000000")

    body = assert_error_shape(response, 404, "NOT_FOUND")
    assert body["detail"] == "Account 00000000-0000-0000-0000-000000000000 was not found."


def test_validation_errors(user_client):
    response = user_client.post("/api/v1/accounts", json={"name": "", "type": "SAFE", "openingBalance": "-1"})

    body = assert_error_shape(response, 422, "VALIDATION_ERROR")
    fields = {error["field"] for error in body["errors"]}
    assert fields == {"name", "type", "openingBalance"}
    assert all(error["location"] == "body" for error in body["errors"])


def test_model_level_validation_message_is_clean(user_client):
    response = user_client.get(
        "/api/v1/transactions", params={"dateFrom": "2026-12-01T00:00:00Z", "dateTo": "2026-11-01T00:00:00Z"}
    )

    body = assert_error_shape(response, 422, "VALIDATION_ERROR")
    assert body["errors"][0]["message"] == "dateFrom must be earlier than dateTo"  # no "Value error, " prefix


def test_framework_errors_use_the_same_shape(user_client):
    unknown = user_client.get("/api/v1/does-not-exist")
    wrong_method = user_client.put("/api/v1/accounts")

    assert_error_shape(unknown, 404, "NOT_FOUND")
    assert_error_shape(wrong_method, 405, "METHOD_NOT_ALLOWED")


def test_401_keeps_its_header(client):
    response = client.get("/api/v1/accounts")

    assert_error_shape(response, 401, "UNAUTHORIZED")
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.fixture
def crashing_route():
    """A temporary endpoint with a BUG in it, removed again after the test."""

    def crash():
        raise RuntimeError("secret internal detail: password=hunter2")

    app.add_api_route("/test-only/crash", crash, methods=["GET"])
    route = app.router.routes[-1]
    yield
    app.router.routes.remove(route)


def test_unexpected_error_is_500_without_internals(crashing_route, caplog):
    app.dependency_overrides[get_db] = override_get_db
    # raise_server_exceptions=False: behave like a real server, return the 500.
    with TestClient(app, raise_server_exceptions=False) as client:
        with caplog.at_level(logging.ERROR):
            response = client.get("/test-only/crash")
    app.dependency_overrides.clear()

    body = assert_error_shape(response, 500, "INTERNAL_ERROR")
    assert "secret" not in response.text  # nothing internal reaches the client ...
    assert "RuntimeError" not in response.text
    # ... but the full traceback IS in our log, with the same request id.
    crash_logs = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert crash_logs
    assert crash_logs[0].exc_info is not None
    assert crash_logs[0].request_id == body["requestId"]


# ------------------------------------------------------------ request ids


def test_every_response_has_a_request_id(client):
    first = client.get("/health")
    second = client.get("/health")

    assert len(first.headers["X-Request-ID"]) == 32
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]


def test_client_request_id_is_kept(client):
    response = client.get("/health", headers={"X-Request-ID": "android-7f3a.2"})

    assert response.headers["X-Request-ID"] == "android-7f3a.2"


def test_unsafe_request_id_is_replaced(client):
    """Newlines or spaces could forge extra log lines; such ids are not trusted."""
    response = client.get("/health", headers={"X-Request-ID": "fake id INFO admin logged in"})

    assert response.headers["X-Request-ID"] != "fake id INFO admin logged in"
    assert len(response.headers["X-Request-ID"]) == 32


# ---------------------------------------------------------------- logging


def test_each_request_is_logged_once_with_its_id(user_client, caplog):
    with caplog.at_level(logging.INFO, logger="app.requests"):
        response = user_client.get("/api/v1/accounts?search=private-text")

    lines = [r for r in caplog.records if r.name == "app.requests"]
    assert len(lines) == 1
    record = lines[0]
    assert record.getMessage().startswith("GET /api/v1/accounts 200 ")
    assert record.status == 200
    assert record.request_id == response.headers["X-Request-ID"]
    assert "private-text" not in record.getMessage()  # query strings are not logged


def test_json_log_format():
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    record.status = 201  # like extra={"status": 201}
    token = request_id_var.set("abc123")
    RequestIdFilter().filter(record)
    request_id_var.reset(token)

    entry = json.loads(JsonFormatter().format(record))

    assert entry["message"] == "hello world"
    assert entry["level"] == "INFO"
    assert entry["request_id"] == "abc123"
    assert entry["status"] == 201
