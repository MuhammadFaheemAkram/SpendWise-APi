"""
Request / response shapes for registration, login and the current user.
"""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, EmailStr, Field, StringConstraints

from app.schemas.common import CamelModel


def normalize_email(value: object) -> object:
    """'  Ali@Example.COM ' -> 'ali@example.com', so emails compare reliably."""
    if isinstance(value, str):
        return value.strip().lower()
    return value


# EmailStr checks the format (needs the email-validator package).
Email = Annotated[EmailStr, BeforeValidator(normalize_email)]

# Length limits only. At least 8 characters; at most 128 so nobody can send a
# 10 MB "password" and make the (deliberately slow) hasher burn CPU.
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]

FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class UserRegister(CamelModel):
    """Body of POST /auth/register."""

    email: Email = Field(examples=["ali@example.com"])
    password: Password = Field(examples=["a-long-secret-phrase"])
    full_name: FullName = Field(examples=["Ali Khan"])


class UserResponse(CamelModel):
    """A user as returned by the API. Note: NO password or hash, ever."""

    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    """
    Body returned by POST /auth/login:

        {"access_token": "eyJ...", "token_type": "bearer", "expires_in": 3600}

    EXCEPTION TO OUR camelCase RULE: the OAuth2 standard (RFC 6749) defines
    these exact snake_case names, and tools such as Swagger's "Authorize"
    button read `access_token`. So this model is a plain BaseModel, not CamelModel.
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds until the token expires
