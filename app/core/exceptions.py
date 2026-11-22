"""
Our own error types, and how EVERY error becomes an HTTP response.

Services raise plain Python errors (they don't know about HTTP):

    raise NotFoundError("Category not found.")

ONE ERROR SHAPE FOR EVERYTHING (Phase 7)
----------------------------------------
Every error the API returns, whoever raised it, looks like this:

    {
      "detail": "Category 9f1c... was not found.",    <- for humans (show it in the app)
      "code": "NOT_FOUND",                             <- for code (switch on it in the app)
      "requestId": "5f2c9a..."                          <- for support (find it in the logs)
    }

and validation errors add the list of bad fields:

    {
      "detail": "Some fields are invalid.",
      "code": "VALIDATION_ERROR",
      "errors": [{"field": "limitAmount", "location": "body", "message": "Input should be greater than 0"}],
      "requestId": "5f2c9a..."
    }

Before Phase 7 there were three shapes: ours ({"detail": "..."}), FastAPI's
validation errors ({"detail": [ {...}, ... ]}, a LIST), and a plain-text
"Internal Server Error" page for crashes. A client needed three parsers.

The codes:
    VALIDATION_ERROR (422)  BUSINESS_RULE (422)  UNAUTHORIZED (401)  FORBIDDEN (403)
    NOT_FOUND (404)  METHOD_NOT_ALLOWED (405)  CONFLICT (409)  INTERNAL_ERROR (500)

Android: one ErrorResponse(detail, code, requestId, errors?) data class, and
`when (error.code)` instead of guessing from the status code and message text.
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for every error we raise on purpose."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "BAD_REQUEST"
    # Extra HTTP response headers (used by UnauthorizedError).
    headers: dict[str, str] | None = None

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class UnauthorizedError(AppError):
    """
    401: "We don't know who you are" - no token, a bad token, an expired token,
    or a wrong email/password at login.

    The HTTP standard says a 401 must tell the client HOW to authenticate,
    via the `WWW-Authenticate` header. "Bearer" = "send a bearer token".
    """

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "UNAUTHORIZED"
    headers = {"WWW-Authenticate": "Bearer"}


class ForbiddenError(AppError):
    """
    403: "We know who you are, but you're not allowed to do this" -
    e.g. a disabled account. (Logging in again won't help, unlike a 401.)
    """

    status_code = status.HTTP_403_FORBIDDEN
    code = "FORBIDDEN"


class BusinessRuleError(AppError):
    """
    422: the JSON is well-formed, but breaks a business rule that needs the
    database to check - e.g. "an EXPENSE can't use the INCOME category Salary"
    or "that account doesn't exist". (Pydantic handles simple field rules;
    these are rules across several rows/tables.)
    """

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "BUSINESS_RULE"


class NotFoundError(AppError):
    """The requested item does not exist -> 404."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "NOT_FOUND"


class ConflictError(AppError):
    """The request clashes with existing data (duplicate, item in use) -> 409."""

    status_code = status.HTTP_409_CONFLICT
    code = "CONFLICT"


# Codes for errors raised by FastAPI / Starlette themselves (unknown URL, wrong method).
CODES_BY_STATUS = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
}


def error_response(
    status_code: int,
    code: str,
    detail: str,
    headers: dict[str, str] | None = None,
    errors: list[dict] | None = None,
) -> JSONResponse:
    """Build the one error shape. Every handler below goes through here."""
    request_id = request_id_var.get()
    content: dict = {"detail": detail, "code": code}
    if errors is not None:
        content["errors"] = errors
    content["requestId"] = request_id

    all_headers = {"X-Request-ID": request_id}
    if headers:
        all_headers.update(headers)
    return JSONResponse(status_code=status_code, content=content, headers=all_headers)


def describe_validation_errors(error: RequestValidationError) -> list[dict]:
    """
    Pydantic's raw errors -> a short, safe list for clients.

        {"loc": ("body", "limitAmount"), "msg": "Input should be greater than 0", "input": "-5", ...}
     -> {"field": "limitAmount", "location": "body", "message": "Input should be greater than 0"}

    SECURITY: Pydantic's raw error includes the `input` the client sent.
    FastAPI's default 422 response echoes it back, so a failed register
    request would send the PASSWORD back in the response (and into any log
    or proxy that records responses). We never include `input`.
    """
    results = []
    for raw in error.errors():
        location = raw["loc"]
        field_parts = []
        for part in location[1:]:  # location[0] is "body" / "query" / "path"
            field_parts.append(str(part))
        message = raw["msg"]
        # Our own validators raise ValueError("...") -> "Value error, ...": drop the prefix.
        message = message.removeprefix("Value error, ")
        results.append(
            {
                "field": ".".join(field_parts) or None,  # None = about the whole body/query
                "location": str(location[0]) if location else None,
                "message": message,
            }
        )
    return results


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the handlers to the app (called once from main.py)."""

    @app.exception_handler(AppError)
    def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        return error_response(error.status_code, error.code, error.message, headers=error.headers)

    @app.exception_handler(RequestValidationError)
    def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        return error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "VALIDATION_ERROR",
            "Some fields are invalid.",
            errors=describe_validation_errors(error),
        )

    @app.exception_handler(StarletteHTTPException)
    def handle_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        # Raised by the framework: unknown URL (404), wrong method (405), ...
        code = CODES_BY_STATUS.get(error.status_code, "HTTP_ERROR")
        return error_response(error.status_code, code, str(error.detail), headers=error.headers)

    @app.exception_handler(IntegrityError)
    def handle_integrity_error(request: Request, error: IntegrityError) -> JSONResponse:
        # Safety net: the DATABASE rejected the write (unique / foreign key rule).
        # Services check first, but two requests at the same moment could both
        # pass that check; the database constraint is the final guard.
        logger.warning("Database constraint rejected a write: %s", error.orig)
        return error_response(status.HTTP_409_CONFLICT, "CONFLICT", "The request conflicts with existing data.")

    @app.exception_handler(Exception)
    def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        """
        A BUG (anything not handled above). Log the full traceback for us;
        send the client NOTHING internal: no traceback, no SQL, no file paths.
        Those help attackers and confuse users. The request id links the two.
        """
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "Something went wrong on our side. Please try again later.",
        )
