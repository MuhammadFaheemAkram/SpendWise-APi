"""
Password hashing and login tokens (JWT).

PASSWORD HASHING
----------------
We NEVER store a password. We store a one-way HASH:

    "correct horse"  ->  "$argon2id$v=19$m=65536,t=3,p=4$7vRw0dq...$Xy9..."

  - one-way: the password cannot be calculated back from the hash
  - salted: the hash contains a random "salt", so two users with the same
    password get different hashes (pre-computed "rainbow tables" are useless)
  - slow on purpose (~50 ms): fine for one login, but makes guessing billions
    of passwords from a stolen database far too slow

Argon2id is the current recommendation (winner of the Password Hashing
Competition). `pwdlib` picks good settings for us.

JSON WEB TOKENS (JWT)
---------------------
After login the server gives the app a TOKEN. The app sends it with every
request in a header:

    Authorization: Bearer eyJhbGciOiJIUzI1NiIs...

A JWT has three parts separated by dots: header.payload.signature

    header    {"alg": "HS256", "typ": "JWT"}
    payload   {"sub": "<user id>", "type": "access", "iat": 1763800000, "exp": 1763803600}
    signature HMAC-SHA256(header + payload, JWT_SECRET_KEY)

The payload is only base64-encoded, NOT encrypted: anyone can read it, so
never put secrets in it. What makes it trustworthy is the SIGNATURE: changing
one character of the payload makes the signature invalid, and only the
server (which knows JWT_SECRET_KEY) can create a valid one.

So the server doesn't need to store sessions: it just verifies the signature
and the expiry time ("stateless" authentication).

Android analogy: like a signed boarding pass. The gate checks the signature
and the date; it doesn't phone the airline for every passenger.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

from app.core.config import settings

# Recommended settings (Argon2id).
password_hasher = PasswordHash.recommended()

# A real hash of a random password. Used when a login email doesn't exist, so
# the response takes as long as a wrong password would (see verify_password).
DUMMY_PASSWORD_HASH = password_hasher.hash("dummy-password-for-timing-only")

TOKEN_TYPE_ACCESS = "access"


class InvalidTokenError(Exception):
    """The token is missing, malformed, tampered with, or expired."""


# ---------------------------------------------------------------- passwords


def hash_password(plain_password: str) -> str:
    return password_hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    True if the password matches the stored hash.

    A stored value that isn't a recognisable hash (for example the "!unusable"
    placeholder the Phase 2 migration gives the demo user) simply never matches.
    """
    try:
        return password_hasher.verify(plain_password, hashed_password)
    except UnknownHashError:
        return False


def waste_time_like_a_password_check(plain_password: str) -> None:
    """
    Run one real (slow) hash check and ignore the result.

    Why: if "unknown email" answered instantly but "wrong password" took 50 ms,
    an attacker could measure response times to find out which emails have
    accounts ("user enumeration"). Doing the same work in both cases hides that.
    """
    password_hasher.verify(plain_password, DUMMY_PASSWORD_HASH)


# ------------------------------------------------------------------- tokens


def create_access_token(user_id: uuid.UUID, expires_in: timedelta | None = None) -> str:
    """Create a signed token that says "this request is from user <user_id>"."""
    if expires_in is None:
        expires_in = timedelta(minutes=settings.access_token_expire_minutes)

    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),  # "subject": who the token is about
        "type": TOKEN_TYPE_ACCESS,  # lets us add other token kinds (refresh) later
        "iat": now,  # "issued at"
        "exp": now + expires_in,  # "expires": PyJWT rejects the token after this
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> uuid.UUID:
    """
    Verify the signature and expiry, and return the user id inside.
    Raises InvalidTokenError for anything wrong.
    """
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            # Always pass the allowed algorithms explicitly. Otherwise an attacker
            # could send a token claiming {"alg": "none"} (no signature at all).
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.PyJWTError as error:  # bad signature, expired, malformed, ...
        raise InvalidTokenError(str(error)) from error

    if payload.get("type") != TOKEN_TYPE_ACCESS:
        raise InvalidTokenError("Not an access token.")

    try:
        return uuid.UUID(payload["sub"])
    except ValueError as error:
        raise InvalidTokenError("Token subject is not a valid user id.") from error


# ---------------------------------------------------------------------------
# REFRESH TOKENS (Phase 8)
# ---------------------------------------------------------------------------
# An access token (JWT) is short-lived (60 min) and NOT stored: the server
# just checks its signature. A refresh token is long-lived (30 days) and IS
# stored, so it can be revoked (logout, theft). It's a random string, not a
# JWT: it only needs to be unguessable and looked up in the database.


def new_refresh_token() -> str:
    """48 random bytes from the OS's secure generator -> ~64 URL-safe characters."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """
    SHA-256 of the token, as 64 hex characters. Only this hash is stored, so a
    database leak doesn't leak usable tokens (like passwords).

    Why SHA-256 here, but slow Argon2 for passwords? A password is short and
    guessable, so hashing must be SLOW to make guessing expensive. A refresh
    token has 384 random bits: nobody can guess it however fast the hash is,
    and a fast hash means every refresh can find its row with one indexed
    lookup (WHERE token_hash = ?).
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

