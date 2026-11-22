"""
Date edge cases for recurring schedules (pure functions, no database).
See app/core/recurrence.py for the anchor rule.
"""

from datetime import date

from app.core.recurrence import add_months, occurrence
from app.models import RecurrenceFrequency

MONTHLY = RecurrenceFrequency.MONTHLY
WEEKLY = RecurrenceFrequency.WEEKLY
YEARLY = RecurrenceFrequency.YEARLY


def test_add_months_clamps_to_the_last_day():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)  # leap year
    assert add_months(date(2026, 3, 31), 1) == date(2026, 4, 30)


def test_add_months_crosses_years():
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)
    assert add_months(date(2026, 12, 1), 1) == date(2027, 1, 1)
    assert add_months(date(2026, 12, 31), 14) == date(2028, 2, 29)


def test_monthly_from_the_31st_does_not_drift():
    """Computed from the anchor: back to the 31st after February."""
    dates = [occurrence(date(2026, 1, 31), MONTHLY, n) for n in range(5)]

    assert dates == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),  # NOT Mar 28: that's the drift the anchor rule prevents
        date(2026, 4, 30),
        date(2026, 5, 31),
    ]


def test_yearly_on_29_february():
    dates = [occurrence(date(2028, 2, 29), YEARLY, n) for n in range(5)]

    assert dates == [
        date(2028, 2, 29),
        date(2029, 2, 28),
        date(2030, 2, 28),
        date(2031, 2, 28),
        date(2032, 2, 29),  # leap year again: back to the 29th
    ]


def test_weekly_crosses_month_and_year():
    dates = [occurrence(date(2026, 12, 24), WEEKLY, n) for n in range(3)]

    assert dates == [date(2026, 12, 24), date(2026, 12, 31), date(2027, 1, 7)]
