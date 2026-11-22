"""
AuthService: registration and login.

    register:        email + password + name  ->  new user (password HASHED) + default categories
    login:           email + password         ->  access token (JWT) + refresh token (Phase 8)
    refresh:         refresh token            ->  NEW access token + NEW refresh token (rotation)
    logout:          refresh token            ->  that login's refresh tokens revoked
    update_profile:  name and/or time zone of the logged-in user (Phase 5)
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, ForbiddenError, UnauthorizedError
from app.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    verify_password,
    waste_time_like_a_password_check,
)
from app.models import RefreshToken, User
from app.repositories import RefreshTokenRepository, UserRepository
from app.schemas import TokenResponse, UserRegister, UserUpdate
from app.services.defaults import add_default_categories

# The SAME message for "no such email" and "wrong password". A different
# message would tell an attacker which emails have accounts.
INVALID_LOGIN_MESSAGE = "Incorrect email or password."
INVALID_REFRESH_MESSAGE = "Your session has ended. Please log in again."

logger = logging.getLogger(__name__)


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.user_repository = UserRepository(db)
        self.refresh_repository = RefreshTokenRepository(db)

    def register(self, data: UserRegister) -> User:
        """Create a user and their default categories in ONE transaction."""
        if self.user_repository.get_by_email(data.email) is not None:
            raise ConflictError("An account with this email already exists.")

        user = User(
            email=data.email,  # already lower-cased by the schema
            full_name=data.full_name,
            hashed_password=hash_password(data.password),  # never store the password itself
            is_active=True,
            time_zone=data.time_zone,
        )
        self.user_repository.add(user)  # flush -> user.id is now known
        add_default_categories(self.db, user)

        # One commit: the user AND their categories are saved together, or neither.
        self.db.commit()
        self.db.refresh(user)
        return user

    def login(self, email: str, password: str) -> TokenResponse:
        """Check the credentials and hand out an access token."""
        user = self.user_repository.get_by_email(email.strip().lower())

        if user is None:
            # Do the same slow work as a real check, so "unknown email" and
            # "wrong password" take the same time (no user enumeration).
            waste_time_like_a_password_check(password)
            raise UnauthorizedError(INVALID_LOGIN_MESSAGE)

        if not verify_password(password, user.hashed_password):
            raise UnauthorizedError(INVALID_LOGIN_MESSAGE)

        # Note: a disabled user (is_active=False) may still log in here, but
        # get_current_user() answers 403 on every protected endpoint.

        # A new login = a new token FAMILY (one per device/session).
        response = self._issue_tokens(user, family_id=uuid.uuid4())
        self.db.commit()
        return response

    def refresh(self, refresh_token: str) -> TokenResponse:
        """
        Swap a refresh token for a new access token AND a new refresh token.

            unknown token                  -> 401
            already used / revoked         -> REUSE: revoke the whole family, 401
            expired                        -> 401
            user disabled                  -> 403
            otherwise                      -> rotate: revoke old, issue new (same family)

        Every 401 has the same message: the app does the same thing in every
        case (go to the login screen), and an attacker learns nothing.
        """
        now = datetime.now(UTC)
        stored = self.refresh_repository.get_by_hash_for_update(hash_refresh_token(refresh_token))
        if stored is None:
            raise UnauthorizedError(INVALID_REFRESH_MESSAGE)

        if stored.revoked_at is not None:
            # Presented AGAIN after it was rotated or revoked: a replay.
            logger.warning("Refresh token reuse detected; revoking family %s.", stored.family_id)
            self.refresh_repository.revoke_family(stored.family_id, now)
            self.db.commit()  # keep the revocation even though we answer 401
            raise UnauthorizedError(INVALID_REFRESH_MESSAGE)

        if stored.expires_at <= now:
            raise UnauthorizedError(INVALID_REFRESH_MESSAGE)

        user = self.user_repository.get_by_id(stored.user_id)
        if user is None:
            raise UnauthorizedError(INVALID_REFRESH_MESSAGE)
        if not user.is_active:
            raise ForbiddenError("This account is disabled.")

        response, new_row = self._issue_tokens_with_row(user, family_id=stored.family_id)
        stored.revoked_at = now
        stored.replaced_by_id = new_row.id
        self.db.commit()  # old revoked + new stored: together or not at all
        return response

    def logout(self, refresh_token: str) -> None:
        """
        Revoke this login's refresh tokens. Always succeeds (204), even for an
        unknown token: the client wants to be logged out, and we don't reveal
        which tokens exist. The access token still works until it expires
        (max 60 min); that's the trade-off of stateless JWTs.
        """
        stored = self.refresh_repository.get_by_hash_for_update(hash_refresh_token(refresh_token))
        if stored is not None:
            self.refresh_repository.revoke_family(stored.family_id, datetime.now(UTC))
        self.db.commit()

    # --------------------------------------------------------------- helpers

    def _issue_tokens(self, user: User, family_id: uuid.UUID) -> TokenResponse:
        response, _ = self._issue_tokens_with_row(user, family_id)
        return response

    def _issue_tokens_with_row(self, user: User, family_id: uuid.UUID) -> tuple[TokenResponse, RefreshToken]:
        access_expires_in = timedelta(minutes=settings.access_token_expire_minutes)
        refresh_expires_in = timedelta(days=settings.refresh_token_expire_days)

        plain_refresh = new_refresh_token()
        row = RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(plain_refresh),  # only the hash is stored
            family_id=family_id,
            expires_at=datetime.now(UTC) + refresh_expires_in,
        )
        self.refresh_repository.add(row)

        response = TokenResponse(
            access_token=create_access_token(user.id, access_expires_in),
            expires_in=int(access_expires_in.total_seconds()),
            refresh_token=plain_refresh,  # the ONLY time the plain token exists on the server
            refresh_expires_in=int(refresh_expires_in.total_seconds()),
        )
        return response, row

    def update_profile(self, user: User, data: UserUpdate) -> User:
        """Change the logged-in user's name and/or time zone."""
        changes = data.model_dump(exclude_unset=True)
        for field_name, new_value in changes.items():
            if new_value is None:
                continue  # both fields are required columns: an explicit null is ignored
            setattr(user, field_name, new_value)

        self.db.commit()
        self.db.refresh(user)
        return user
