"""Works out a day's operating window and its free and booked intervals. Pure functions."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.bookings.rules import is_working_day
from app.config import Settings
from app.models import Booking


@dataclass(frozen=True)
class Interval:
    start_at: datetime
    end_at: datetime
    booking_id: uuid.UUID | None  # None means the room is free

    @property
    def status(self) -> str:
        return "free" if self.booking_id is None else "booked"


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """The calendar day in the office time zone, as [midnight, next midnight)."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return start, end


def operating_window(day: date, settings: Settings) -> tuple[datetime, datetime] | None:
    """The bookable part of the day, or None if the day is not a working day.

    With no office hours configured, the whole calendar day is the window.
    """
    if not is_working_day(day, settings):
        return None
    if settings.office_open is not None and settings.office_close is not None:
        return (
            datetime.combine(day, settings.office_open, tzinfo=settings.tz),
            datetime.combine(day, settings.office_close, tzinfo=settings.tz),
        )
    return day_bounds(day, settings.tz)


def build_intervals(
    window: tuple[datetime, datetime], bookings: Sequence[Booking]
) -> list[Interval]:
    """Split the window into alternating free and booked intervals.

    `bookings` must be confirmed, non-overlapping and sorted by start time (the
    database guarantees the first two). A booking that starts before the window
    or ends after it, such as one running over from the previous day, is
    clipped to the window.
    """
    window_start, window_end = window
    intervals: list[Interval] = []
    cursor = window_start
    for booking in bookings:
        start = max(booking.start_at, window_start)
        end = min(booking.end_at, window_end)
        if start >= end:
            continue  # entirely outside the window
        if start > cursor:
            intervals.append(Interval(cursor, start, None))
        intervals.append(Interval(start, end, booking.id))
        cursor = end
    if cursor < window_end:
        intervals.append(Interval(cursor, window_end, None))
    return intervals
