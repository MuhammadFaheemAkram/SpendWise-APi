"""
RefreshTokenRepository: queries for the `refresh_tokens` table (Phase 8).
"""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import RefreshToken


class RefreshTokenRepository:
    def __init__(self, db: Session):
        self.db = db

    def add(self, token: RefreshToken) -> RefreshToken:
        self.db.add(token)
        self.db.flush()  # gives token.id, needed for replaced_by_id
        return token

    def get_by_hash_for_update(self, token_hash: str) -> RefreshToken | None:
        """
        Find a token by its hash and LOCK the row (FOR UPDATE) until commit.

        Why lock? The Android app may send two refresh requests at the same
        moment with the same token (two API calls both got a 401). Without the
        lock, both could read "not revoked yet" and BOTH get a new token,
        leaving two valid branches. With it, the second request waits, then
        sees revoked_at set: a reuse.
        """
        statement = (
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalars(statement).first()

    def revoke_family(self, family_id: uuid.UUID, now: datetime) -> None:
        """Revoke every still-active token of one login (one UPDATE statement)."""
        statement = (
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        self.db.execute(statement)
