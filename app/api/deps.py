"""
FastAPI dependencies (dependency injection).

Chain for a protected request (Phase 2):

    Authorization: Bearer <token>
        -> oauth2_scheme          reads the token from the header (401 if missing)
        -> get_current_user()     verifies it and loads the User (401 / 403)
        -> get_category_service() builds CategoryService(db, user)
        -> endpoint

Because the services depend on get_current_user, EVERY endpoint that uses a
service is automatically protected - there is no way to forget it on one route.

Android analogy: Hilt @Provides functions; the token check is like an OkHttp
interceptor, but on the server side.
"""

from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import InvalidTokenError, decode_access_token
from app.models import User
from app.repositories import UserRepository
from app.services import (
    AccountService,
    AuthService,
    BudgetService,
    CategoryService,
    RecurringService,
    ReportService,
    SettingsService,
    TransactionService,
)
from app.core.clock import Clock, get_clock

# "A SQLAlchemy Session, created by get_db()".
DbSession = Annotated[Session, Depends(get_db)]

# Reads "Authorization: Bearer <token>" from the request.
#  - tokenUrl tells Swagger UI where to log in, which adds the "Authorize"
#    button to /docs.
#  - auto_error=False: if the header is missing we raise OUR UnauthorizedError,
#    so every 401 has the same {"detail": ...} shape.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_v1_prefix}/auth/login", auto_error=False)


def get_current_user(
    db: DbSession,
    token: Annotated[str | None, Depends(oauth2_scheme)],
) -> User:
    """
    Turn the bearer token into the logged-in User.

        no token / bad signature / expired / unknown user  -> 401
        valid token but account disabled                    -> 403
    """
    if token is None:
        raise UnauthorizedError("Not authenticated. Log in and send 'Authorization: Bearer <token>'.")

    try:
        user_id = decode_access_token(token)
    except InvalidTokenError:
        # Don't tell the caller WHY (expired? forged?) - just that it's invalid.
        raise UnauthorizedError("Invalid or expired token. Please log in again.")

    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        # The token is genuine, but the user was deleted after it was issued.
        raise UnauthorizedError("Invalid or expired token. Please log in again.")

    if not user.is_active:
        raise ForbiddenError("This account is disabled.")

    return user


# "The logged-in User" - add `user: CurrentUser` to any endpoint that needs it.
CurrentUser = Annotated[User, Depends(get_current_user)]


def get_auth_service(db: DbSession) -> AuthService:
    return AuthService(db)


def get_category_service(db: DbSession, user: CurrentUser) -> CategoryService:
    return CategoryService(db, user)


def get_account_service(db: DbSession, user: CurrentUser) -> AccountService:
    return AccountService(db, user)


def get_transaction_service(db: DbSession, user: CurrentUser) -> TransactionService:
    return TransactionService(db, user)


def get_budget_service(db: DbSession, user: CurrentUser) -> BudgetService:
    return BudgetService(db, user)


def get_report_service(db: DbSession, user: CurrentUser) -> ReportService:
    return ReportService(db, user)


# Phase 6: "what time is it?" is a dependency too, so tests can freeze time
# with app.dependency_overrides[get_clock] (see app/core/clock.py).
ClockDep = Annotated[Clock, Depends(get_clock)]


def get_recurring_service(db: DbSession, user: CurrentUser, clock: ClockDep) -> RecurringService:
    return RecurringService(db, user, clock)


def get_settings_service(db: DbSession, user: CurrentUser) -> SettingsService:
    return SettingsService(db, user)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
CategoryServiceDep = Annotated[CategoryService, Depends(get_category_service)]
AccountServiceDep = Annotated[AccountService, Depends(get_account_service)]
TransactionServiceDep = Annotated[TransactionService, Depends(get_transaction_service)]
BudgetServiceDep = Annotated[BudgetService, Depends(get_budget_service)]
ReportServiceDep = Annotated[ReportService, Depends(get_report_service)]
RecurringServiceDep = Annotated[RecurringService, Depends(get_recurring_service)]
SettingsServiceDep = Annotated[SettingsService, Depends(get_settings_service)]
