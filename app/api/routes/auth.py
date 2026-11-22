"""
Authentication endpoints (all under /api/v1):

    POST /auth/register   create an account            -> 201 (409 if the email is taken)
    POST /auth/login      email + password -> token     -> 200 (401 if wrong)
    GET  /auth/me         who am I? (needs a token)     -> 200 (401 / 403)
    PATCH /auth/me        change name / time zone       -> 200 (Phase 5)

HOW THE APP USES THIS
    1. POST /auth/register once (sign-up screen).
    2. POST /auth/login -> keep `access_token` (Android: DataStore / encrypted prefs).
    3. Send `Authorization: Bearer <access_token>` with every other request.
    4. On 401, send the user back to the login screen.

TRY IT IN SWAGGER (/docs)
    Register, then click "Authorize" (top right), type your email in "username"
    and your password, and every request from the page is sent with the token.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import AuthServiceDep, CurrentUser
from app.schemas import TokenResponse, UserRegister, UserResponse, UserUpdate

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_in: UserRegister, service: AuthServiceDep):
    """
    Create an account. The new user gets the 8 default categories.
    **409** if the email is already registered, **422** for a bad email or a
    password shorter than 8 characters.
    """
    return service.register(user_in)


@router.post("/login", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], service: AuthServiceDep):
    """
    Exchange email + password for an access token.

    The body is FORM data, not JSON (`Content-Type: application/x-www-form-urlencoded`),
    because the OAuth2 "password flow" standard requires it:

        username=ali@example.com&password=a-long-secret-phrase

    `username` holds the EMAIL - the standard calls the field "username".
    (Android/Retrofit: `@FormUrlEncoded` + `@Field("username")`.)
    """
    return service.login(email=form.username, password=form.password)


@router.get("/me", response_model=UserResponse)
def read_current_user(user: CurrentUser):
    """The logged-in user. The simplest way to check that a token works."""
    return user


@router.patch("/me", response_model=UserResponse)
def update_current_user(user_in: UserUpdate, user: CurrentUser, service: AuthServiceDep):
    """
    Change your name and/or time zone (an IANA name such as `Asia/Karachi`).

    The time zone decides where months start for budgets, the dashboard and
    reports. The Android app can send `TimeZone.getDefault().id` after login.
    """
    return service.update_profile(user, user_in)
