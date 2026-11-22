"""
SettingsService: read and change the logged-in user's settings (Phase 7).

Settings are columns on the user row, so "saving settings" is just updating
the user. Changing a setting changes behaviour everywhere at once:
  - currency         -> default for new accounts, new budgets, and reports
  - budgetStartDay   -> where budget / dashboard / report months start
  - timeZone         -> where days and months start; when recurring rules are due
"""

from sqlalchemy.orm import Session

from app.models import User
from app.schemas.settings import SettingsUpdate


class SettingsService:
    def __init__(self, db: Session, user: User):
        self.db = db
        self.user = user

    def get_settings(self) -> User:
        # The response model (SettingsResponse) picks the setting fields from the user.
        return self.user

    def update_settings(self, data: SettingsUpdate) -> User:
        changes = data.model_dump(exclude_unset=True)
        for field_name, new_value in changes.items():
            if new_value is None:
                continue  # every setting is a required column: an explicit null is ignored
            setattr(self.user, field_name, new_value)

        self.db.commit()
        self.db.refresh(self.user)
        return self.user
