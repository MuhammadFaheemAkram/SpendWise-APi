"""
Our own error types and how they become HTTP responses.

Services raise plain Python errors (they don't know about HTTP):

    raise NotFoundError("Category not found.")

and the handlers below turn them into JSON responses:

    404  {"detail": "Category not found."}

`{"detail": ...}` is the same shape FastAPI uses for its own errors (e.g. 422
validation errors), so the Android app only needs ONE error parser.
"""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError


class AppError(Exception):
    """Base class for every error we raise on purpose."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    """The requested item does not exist -> 404."""

    status_code = status.HTTP_404_NOT_FOUND


class ConflictError(AppError):
    """The request clashes with existing data (duplicate, item in use) -> 409."""

    status_code = status.HTTP_409_CONFLICT


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the handlers to the app (called once from main.py)."""

    @app.exception_handler(AppError)
    def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        return JSONResponse(status_code=error.status_code, content={"detail": error.message})

    @app.exception_handler(IntegrityError)
    def handle_integrity_error(request: Request, error: IntegrityError) -> JSONResponse:
        # Safety net: the DATABASE rejected the write (unique / foreign key rule).
        # Services check first, but two requests at the same moment could both
        # pass that check; the database constraint is the final guard.
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "The request conflicts with existing data."},
        )
