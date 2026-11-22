"""
Calendar-month and time-zone helpers.

A month is written "2026-11" in the API, like the Android app's "yyyy-MM"
month key. In Python and PostgreSQL it is the FIRST DAY of that month:
date(2026, 11, 1). A real `date` (not the text "2026-11") can be compared,
sorted and checked by the database.

Which transactions are "in November"? The same half-open range as Phase 3:

    [Nov 1 00:00, Dec 1 00:00)    start included, end excluded

TIME ZONES (Phase 5)
--------------------
"Nov 1 00:00" depends on WHERE the user is. Midnight in Karachi (UTC+5) is
19:00 UTC on Oct 31. So every month range is built in the USER'S time zone
(users.time_zone, e.g. "Asia/Karachi"), then compared with the stored UTC
moments. Phase 4 used UTC midnight for everyone: a purchase at 01:00 on
Dec 1 in Karachi wrongly counted towards November. Fixed here.

Python's `zoneinfo` knows every zone's rules, including daylight saving time:
New York's November starts at 04:00 UTC (summer time) and its December at
05:00 UTC (winter time), and `month_range` gets both right.

BUDGET START DAY (Phase 7)
--------------------------
Many people are paid on the 25th, so their "month" runs from the 25th to the
24th. users.budget_start_day (1-28, default 1) moves the start of every month
for budgets, the dashboard and reports. The month LABEL is the month the
cycle starts in:

    start day 25:  "2026-11"  =  [Nov 25 00:00, Dec 25 00:00)   (user's time zone)

Why at most 28? Day 29, 30 or 31 doesn't exist in every month (no Feb 30),
and "the cycle starts on a day that doesn't exist" has no good answer.
Banking apps limit it the same way. With 1-28, every cycle is simply
"day N of this month until day N of the next month".
"""

from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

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


def previous_month(month: date) -> date:
    """date(2026, 1, 1) -> date(2025, 12, 1). January rolls back to December."""
    if month.month == 1:
        return date(month.year - 1, 12, 1)
    return date(month.year, month.month - 1, 1)


@lru_cache(maxsize=1)
def known_time_zones() -> frozenset[str]:
    """
    Every IANA time zone name Python knows ("Asia/Karachi", "Europe/Berlin", ...).
    Loaded once, then remembered (@lru_cache): reading the list is slow-ish.
    """
    return frozenset(available_timezones())


def check_time_zone(name: str) -> str:
    """Return the name if it's a real IANA zone, else raise ValueError (-> 422)."""
    if name not in known_time_zones():
        raise ValueError(f"Unknown time zone '{name}'. Use an IANA name such as 'Asia/Karachi' or 'UTC'.")
    return name


def current_month(time_zone: str = "UTC", start_day: int = 1, now: datetime | None = None) -> date:
    """
    The month (cycle) it is NOW for the user, as its label date(y, m, 1).

      - At 23:30 UTC on Nov 30 it is already December in Karachi.
      - With start day 25, on Nov 22 the cycle is still "2026-10"
        (Oct 25 - Nov 25); from Nov 25 it is "2026-11".

    Trick: step back (start_day - 1) days, then take that date's month.
    Nov 22 - 24 days = Oct 29 -> October.  Nov 25 - 24 days = Nov 1 -> November.

    `now` can be passed in (tests, or a Clock); default: the real time.
    """
    if now is None:
        now = datetime.now(ZoneInfo(time_zone))
    local_date = now.astimezone(ZoneInfo(time_zone)).date()
    shifted = local_date - timedelta(days=start_day - 1)
    return date(shifted.year, shifted.month, 1)


def month_range(month: date, time_zone: str = "UTC", start_day: int = 1) -> tuple[datetime, datetime]:
    """
    The half-open range [start, end) of one month (cycle) in the user's time zone:

        date(2026, 11, 1), "Asia/Karachi"
            -> (2026-11-01 00:00+05:00, 2026-12-01 00:00+05:00)
             = (2026-10-31 19:00Z,      2026-11-30 19:00Z)

        date(2026, 11, 1), "UTC", start_day=25
            -> (2026-11-25 00:00Z, 2026-12-25 00:00Z)

    Use as:  occurred_at >= start AND occurred_at < end
    (PostgreSQL compares the exact moments, whatever the offsets.)
    """
    zone = ZoneInfo(time_zone)
    start = datetime(month.year, month.month, start_day, tzinfo=zone)
    following = next_month(month)
    end = datetime(following.year, following.month, start_day, tzinfo=zone)
    return start, end
