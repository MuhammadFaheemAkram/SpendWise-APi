"""
AuthService: registration and login.

    register:        email + password + name  ->  new user (password HASHED) + default categories
    login:           email + password         ->  signed access token (JWT)
    update_profile:  name and/or time zone of the logged-in user (Phase 5)
"""

from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, UnauthorizedError
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
    waste_time_like_a_password_check,
)
from app.models import User
from app.repositories import UserRepository
from app.schemas import TokenResponse, UserRegister, UserUpdate
from app.services.defaults import add_default_categories

# The SAME message for "no such email" and "wrong password". A different
# message would tell an attacker which emails have accounts.
INVALID_LOGIN_MESSAGE = "Incorrect email or password."


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.user_repository = UserRepository(db)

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

        expires_in = timedelta(minutes=settings.access_token_expire_minutes)
        token = create_access_token(user.id, expires_in)
        return TokenResponse(access_token=token, expires_in=int(expires_in.total_seconds()))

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
