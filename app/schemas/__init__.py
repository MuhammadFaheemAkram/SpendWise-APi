"""Pydantic schemas: the shape of JSON request and response bodies."""

from app.schemas.account import AccountCreate, AccountResponse, AccountUpdate
from app.schemas.auth import TokenResponse, UserRegister, UserResponse
from app.schemas.category import CategoryCreate, CategoryResponse, CategoryUpdate
from app.schemas.health import HealthResponse

__all__ = [
    "AccountCreate",
    "AccountResponse",
    "AccountUpdate",
    "CategoryCreate",
    "CategoryResponse",
    "CategoryUpdate",
    "HealthResponse",
    "TokenResponse",
    "UserRegister",
    "UserResponse",
]
