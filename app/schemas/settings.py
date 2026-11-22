"""
Request / response shapes for per-user settings (Phase 7).

Android: AppSettings / SettingsRepository. What moved to the server, and why:

    currencyCode            -> currency          server needs it (default for accounts, budgets, reports)
    monthlyBudgetStartDay   -> budgetStartDay    server needs it (budget and report months)
    notificationsEnabled    -> notificationsEnabled  server will send reminders (later)
    (Phase 5)               -> timeZone          server needs it (months, recurring due dates)
    darkModeEnabled         stays on the phone: a display choice, can differ per device
    demoDataInitialized     stays on the phone: describes that device's local database

Rule of thumb: a setting goes to the server when the SERVER's behaviour
depends on it, or when it must follow the user to every device.
"""

from typing import Annotated

from pydantic import ConfigDict, Field

from app.schemas.common import CamelModel, CurrencyCode, TimeZoneName

BudgetStartDay = Annotated[int, Field(ge=1, le=28)]


class SettingsResponse(CamelModel):
    time_zone: str
    currency: str
    budget_start_day: int
    notifications_enabled: bool


class SettingsUpdate(CamelModel):
    """Body of PATCH /settings. Only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")  # e.g. "darkModeEnabled" -> 422: not a server setting

    time_zone: TimeZoneName | None = Field(default=None, examples=["Asia/Karachi"])
    currency: CurrencyCode | None = Field(default=None, examples=["PKR"])
    budget_start_day: BudgetStartDay | None = Field(default=None, examples=[25])
    notifications_enabled: bool | None = None
