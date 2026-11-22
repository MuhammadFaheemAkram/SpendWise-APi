"""
A replaceable clock (Phase 6).

Code that asks "what time is it?" by calling datetime.now() directly can't
be tested reliably: a test about "rent on the 31st" would only pass on the
31st. So code that depends on the current time asks a CLOCK object instead:

    production:  Clock()                         -> the real time
    tests:       FixedClock(datetime(2026, 1, 31, 12, 0, tzinfo=UTC))

FastAPI endpoints get it through a dependency (get_clock), so a test can
swap it with app.dependency_overrides, exactly like get_db.

Android analogy: injecting java.time.Clock (or a TimeProvider interface)
with Hilt, and using Clock.fixed(...) in unit tests.
"""

from datetime import UTC, datetime


class Clock:
    """The real clock. Always returns an AWARE datetime in UTC."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock(Clock):
    """A clock frozen at one moment. Move it with `set()` to simulate time passing."""

    def __init__(self, moment: datetime):
        self.moment = moment

    def now(self) -> datetime:
        return self.moment

    def set(self, moment: datetime) -> None:
        self.moment = moment


def get_clock() -> Clock:
    """FastAPI dependency: the real clock (tests override it)."""
    return Clock()
