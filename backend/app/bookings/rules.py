"""Checks a requested booking time against the configured rules.

Pure functions: no database access, and "now" is passed in, so every rule can
be tested directly. Optional rules that are unset in the settings are skipped;
the technical maximum duration always applies. All wall-clock rules are
evaluated in the office time zone.
"""

from datetime import UTC, date, datetime, timedelta

from app.config import WEEKDAYS, Settings


class BookingRuleError(Exception):
    """The requested time breaks a rule. The message is safe to show to the employee."""


def _on_slot_boundary(local: datetime, slot_minutes: int) -> bool:
    minutes = local.hour * 60 + local.minute
    return local.second == 0 and local.microsecond == 0 and minutes % slot_minutes == 0


def is_working_day(day: date, settings: Settings) -> bool:
    return settings.working_days is None or WEEKDAYS[day.weekday()] in settings.working_days


def validate_booking_time(
    start_at: datetime, end_at: datetime, settings: Settings, now: datetime
) -> None:
    """Raise BookingRuleError unless [start_at, end_at) is a bookable interval."""
    if end_at <= start_at:
        raise BookingRuleError("end_at must be after start_at.")

    tz = settings.tz
    try:
        local_start, local_end = start_at.astimezone(tz), end_at.astimezone(tz)
        # Real elapsed time. Subtracting two datetimes that share one tzinfo (for
        # example a single ZoneInfo) compares wall clocks and ignores DST, so
        # measure in UTC instead.
        duration = end_at.astimezone(UTC) - start_at.astimezone(UTC)
    except OverflowError as exc:
        raise BookingRuleError("The requested dates are out of range.") from exc
    zone = settings.office_timezone

    slot = settings.slot_minutes
    if not (_on_slot_boundary(local_start, slot) and _on_slot_boundary(local_end, slot)):
        raise BookingRuleError(
            f"Bookings must start and end on {slot}-minute boundaries ({zone} time)."
        )

    if start_at < now:
        raise BookingRuleError("Bookings cannot start in the past.")

    # The last calendar day the booking touches. Ending at midnight does not touch the next day.
    last_day = (local_end - timedelta(microseconds=1)).date()

    if settings.office_open is not None and settings.office_close is not None:
        within_hours = (
            local_start.date() == local_end.date()
            and local_start.time() >= settings.office_open
            and local_end.time() <= settings.office_close
        )
        if not within_hours:
            raise BookingRuleError(
                "Bookings must be within office hours on a single day, "
                f"{settings.office_open:%H:%M} to {settings.office_close:%H:%M} ({zone} time)."
            )

    # Technical maximum: always enforced, whatever the optional policies say.
    max_hours = settings.max_booking_duration_hours
    if duration > timedelta(hours=max_hours):
        unit = "hour" if max_hours == 1 else "hours"
        raise BookingRuleError(f"A booking can be at most {max_hours} {unit} long.")

    if settings.working_days is not None:
        # Weekdays repeat every 7 days, so checking the first 7 days the booking
        # touches covers every later one, and finds the same earliest non-working
        # day. The work stays constant however long the booking is allowed to be.
        first_day = local_start.date()
        days_touched = (last_day - first_day).days + 1
        for offset in range(min(days_touched, 7)):
            day = first_day + timedelta(days=offset)
            if not is_working_day(day, settings):
                raise BookingRuleError(f"{day:%A %d %B %Y} is not a working day.")

    if settings.max_booking_minutes is not None:
        if duration > timedelta(minutes=settings.max_booking_minutes):
            raise BookingRuleError(
                f"A booking can be at most {settings.max_booking_minutes} minutes long."
            )

    if settings.max_advance_days is not None:
        latest = now.astimezone(tz).date() + timedelta(days=settings.max_advance_days)
        if local_start.date() > latest:
            raise BookingRuleError(
                f"Bookings can be made at most {settings.max_advance_days} days in advance."
            )
