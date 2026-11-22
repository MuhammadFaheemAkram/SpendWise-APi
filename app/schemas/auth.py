"""
Request / response shapes for registration, login and the current user.
"""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, StringConstraints

from app.schemas.common import CamelModel, TimeZoneName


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
    # Optional: the app sends the phone's zone (TimeZone.getDefault().id).
    time_zone: TimeZoneName = Field(default="UTC", examples=["Asia/Karachi"])


class UserUpdate(CamelModel):
    """Body of PATCH /auth/me. Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")  # email / password changes are not handled here

    full_name: FullName | None = None
    time_zone: TimeZoneName | None = Field(default=None, examples=["Europe/Berlin"])


class UserResponse(CamelModel):
    """A user as returned by the API. Note: NO password or hash, ever."""

    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    time_zone: str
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
