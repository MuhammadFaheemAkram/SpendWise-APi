"""
Calendar-month helpers (Phase 4).

A budget belongs to ONE calendar month, written "2026-11" in the API, like the
Android app's "yyyy-MM" month key. In Python and PostgreSQL it is stored as the
FIRST DAY of that month: date(2026, 11, 1). A real `date` (not the text
"2026-11") can be compared, sorted and checked by the database.

Which transactions are "in November"? The same half-open range as Phase 3:

    [Nov 1 00:00, Dec 1 00:00)    start included, end excluded

TIME ZONE - a known limitation, fixed in Phase 5
------------------------------------------------
"Nov 1 00:00" depends on WHERE you are: midnight in Karachi is 19:00 UTC on
Oct 31. Phase 4 uses UTC midnight for everyone. So a purchase at 01:00 on
Dec 1 in Karachi (20:00 UTC Nov 30) counts towards the November budget.
Phase 5 adds the user's time zone and passes it in here.
"""

from datetime import UTC, date, datetime

# Keeps dates sensible and makes "next month" always valid (date() stops at 9999).
FIRST_YEAR = 1900
LAST_YEAR = 2999


def parse_month_key(text: str) -> date:
    """
    "2026-11" -> date(2026, 11, 1). Raises ValueError with a readable message.

    Plain string checks instead of a regex, so each mistake gets its own message.
    """
    parts = text.strip().split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2:
        raise ValueError("Use the format YYYY-MM, for example 2026-11")
    if not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("Use the format YYYY-MM, for example 2026-11")

    year = int(parts[0])
    month = int(parts[1])
    if month < 1 or month > 12:
        raise ValueError("The month must be between 01 and 12")
    if year < FIRST_YEAR or year > LAST_YEAR:
        raise ValueError(f"The year must be between {FIRST_YEAR} and {LAST_YEAR}")
    return date(year, month, 1)


def format_month_key(month: date) -> str:
    """date(2026, 11, 1) -> "2026-11"."""
    return month.strftime("%Y-%m")


def next_month(month: date) -> date:
    """date(2026, 12, 1) -> date(2027, 1, 1). December rolls over to January."""
    if month.month == 12:
        return date(month.year + 1, 1, 1)
    return date(month.year, month.month + 1, 1)


def current_month() -> date:
    """The first day of the current month, in UTC."""
    today = datetime.now(UTC).date()
    return date(today.year, today.month, 1)


def month_range_utc(month: date) -> tuple[datetime, datetime]:
    """
    The half-open range [start, end) of one month, as UTC moments:

        date(2026, 11, 1) -> (2026-11-01 00:00Z, 2026-12-01 00:00Z)

    Use as:  occurred_at >= start AND occurred_at < end
    """
    start = datetime(month.year, month.month, 1, tzinfo=UTC)
    following = next_month(month)
    end = datetime(following.year, following.month, 1, tzinfo=UTC)
    return start, end
