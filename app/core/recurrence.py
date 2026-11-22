"""
Date maths for recurring transactions (Phase 6).

THE ANCHOR RULE
---------------
Every occurrence is calculated from the START date (the "anchor") and its
number n, never from the previous occurrence:

    occurrence(start, MONTHLY, n) = start + n months

Why it matters: "rent on the 31st", started on Jan 31:

    from the anchor:            Jan 31, Feb 28, Mar 31, Apr 30, May 31   correct
    from the previous one:      Jan 31, Feb 28, Mar 28, Apr 28, May 28   drifted

Stepping from the previous date loses the 31st forever after February.
Computing from the anchor clamps only the months that are too short.

CLAMPING
--------
A day that doesn't exist in the target month becomes that month's last day:
    Jan 31 + 1 month  -> Feb 28 (Feb 29 in a leap year)
    Feb 29 + 1 year   -> Feb 28 (the next year isn't a leap year)
    Feb 29 + 4 years  -> Feb 29 (leap year again)

Android equivalent: java.time.LocalDate.plusMonths() clamps the same way.
"""

import calendar
from datetime import date, timedelta

from app.models.enums import RecurrenceFrequency


def add_months(start: date, months: int) -> date:
    """
    date(2026, 1, 31), 1 -> date(2026, 2, 28).

    Count months from year 0 so a year boundary is plain arithmetic:
    Nov 2026 + 3 months = month number 24322 + 3 -> Feb 2027.
    """
    month_number = start.year * 12 + (start.month - 1) + months
    year = month_number // 12
    month = month_number % 12 + 1

    # calendar.monthrange(year, month) -> (weekday of the 1st, number of days)
    days_in_month = calendar.monthrange(year, month)[1]
    day = min(start.day, days_in_month)
    return date(year, month, day)


def occurrence(start: date, frequency: RecurrenceFrequency, n: int) -> date:
    """
    The n-th occurrence (n = 0 is the start date itself).

        occurrence(date(2026, 1, 31), MONTHLY, 2) -> date(2026, 3, 31)
    """
    if frequency == RecurrenceFrequency.WEEKLY:
        return start + timedelta(weeks=n)
    if frequency == RecurrenceFrequency.MONTHLY:
        return add_months(start, n)
    if frequency == RecurrenceFrequency.YEARLY:
        return add_months(start, 12 * n)
    raise ValueError(f"Unknown frequency {frequency}")
