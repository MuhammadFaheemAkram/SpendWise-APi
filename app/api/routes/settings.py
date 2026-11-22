"""
Settings endpoints (under /api/v1, need login):

    GET   /settings     your settings
    PATCH /settings     change some of them

    {"timeZone": "Asia/Karachi", "currency": "PKR",
     "budgetStartDay": 25, "notificationsEnabled": true}

Android: replaces the server-relevant part of DataStoreSettingsRepository.
Dark mode stays in the app's DataStore (see app/schemas/settings.py for why).
"""

from fastapi import APIRouter

from app.api.deps import SettingsServiceDep
from app.schemas.settings import SettingsResponse, SettingsUpdate

router = APIRouter(prefix="/settings", tags=["Settings"])


@router.get("", response_model=SettingsResponse)
def get_settings(service: SettingsServiceDep):
    return service.get_settings()


@router.patch("", response_model=SettingsResponse)
def update_settings(settings_in: SettingsUpdate, service: SettingsServiceDep):
    """
    **422** for an unknown time zone, a currency that isn't 3 letters, a
    budget start day outside 1-28, or a field that isn't a server setting
    (like `darkModeEnabled`).
    """
    return service.update_settings(settings_in)
