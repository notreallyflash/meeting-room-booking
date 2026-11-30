"""Booking time rules and the day schedule. Pure logic, no database."""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.bookings import rules
from app.bookings.rules import BookingRuleError, validate_booking_time
from app.bookings.schedule import build_intervals, day_bounds, operating_window
from app.models import Booking
from tests.conftest import KUWAIT, make_settings

# A fixed "now": Sunday 1 November 2026, 09:00 in Kuwait.
NOW = datetime(2026, 11, 1, 9, 0, tzinfo=KUWAIT)
SUNDAY = date(2026, 11, 1)
FRIDAY = date(2026, 11, 6)


def kw(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=KUWAIT)


def check(start: datetime, end: datetime, **rules: object) -> None:
    validate_booking_time(start, end, make_settings(**rules), NOW)


def rejected(start: datetime, end: datetime, **rules: object) -> str:
    with pytest.raises(BookingRuleError) as raised:
        check(start, end, **rules)
    return str(raised.value)


# --- Rules that always apply ----------------------------------------------------


def test_a_future_slot_aligned_booking_is_accepted() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 11))


def test_end_must_be_after_start() -> None:
    assert "after start_at" in rejected(kw(SUNDAY, 11), kw(SUNDAY, 10))
    assert "after start_at" in rejected(kw(SUNDAY, 10), kw(SUNDAY, 10))


def test_start_in_the_past_is_rejected() -> None:
    assert "past" in rejected(kw(SUNDAY, 8), kw(SUNDAY, 10))


def test_booking_starting_exactly_now_is_accepted() -> None:
    check(NOW, NOW + timedelta(minutes=30))


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (kw(SUNDAY, 10, 15), kw(SUNDAY, 11)),
        (kw(SUNDAY, 10), kw(SUNDAY, 10, 45)),
        (kw(SUNDAY, 10).replace(second=1), kw(SUNDAY, 11)),
    ],
)
def test_times_off_the_slot_grid_are_rejected(start: datetime, end: datetime) -> None:
    assert "30-minute" in rejected(start, end)


def test_slot_length_comes_from_settings() -> None:
    check(kw(SUNDAY, 10, 15), kw(SUNDAY, 10, 30), slot_minutes=15)
    assert "60-minute" in rejected(kw(SUNDAY, 10, 30), kw(SUNDAY, 11, 30), slot_minutes=60)


def test_slot_boundaries_are_judged_in_office_time_not_utc() -> None:
    # 07:00 UTC is 10:00 in Kuwait: the same instant, written differently.
    check(datetime(2026, 11, 1, 7, 0, tzinfo=UTC), datetime(2026, 11, 1, 8, 0, tzinfo=UTC))


# --- Optional rules are off unless configured ------------------------------------


def test_with_no_optional_rules_any_future_time_is_bookable() -> None:
    check(kw(FRIDAY, 2), kw(FRIDAY, 3))  # middle of the night
    check(kw(SUNDAY, 23), kw(SUNDAY + timedelta(days=1), 1))  # across midnight
    check(kw(SUNDAY, 10), kw(SUNDAY, 18))  # the default technical maximum, eight hours
    check(kw(date(2028, 1, 3), 10), kw(date(2028, 1, 3), 11))  # more than a year ahead


# --- Technical maximum duration (always enforced) ---------------------------------


def test_booking_within_the_technical_maximum_is_accepted() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 17, 30))  # 7 h 30


def test_booking_of_exactly_the_technical_maximum_is_accepted() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 18))  # 8 h, the default
    check(kw(SUNDAY, 20), kw(SUNDAY + timedelta(days=1), 4))  # 8 h across midnight


def test_booking_just_over_the_technical_maximum_is_rejected() -> None:
    message = rejected(kw(SUNDAY, 10), kw(SUNDAY, 18, 30))  # one slot too long

    assert message == "A booking can be at most 8 hours long."


def test_booking_far_into_the_future_is_rejected_by_the_technical_maximum() -> None:
    far_end = datetime(9999, 12, 30, tzinfo=UTC)

    assert "at most 8 hours" in rejected(kw(SUNDAY, 10), far_end)


def test_technical_maximum_follows_configuration() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 12), max_booking_duration_hours=2)
    assert rejected(kw(SUNDAY, 10), kw(SUNDAY, 12, 30), max_booking_duration_hours=2) == (
        "A booking can be at most 2 hours long."
    )
    assert rejected(kw(SUNDAY, 10), kw(SUNDAY, 11, 30), max_booking_duration_hours=1) == (
        "A booking can be at most 1 hour long."
    )
    check(kw(SUNDAY, 10), kw(SUNDAY, 22), max_booking_duration_hours=12)


def test_technical_maximum_measures_real_elapsed_time_across_dst() -> None:
    london = ZoneInfo("Europe/London")
    # 31 October 2027: clocks go back at 02:00, so 00:00 to 07:00 local is 8 real hours.
    check(
        datetime(2027, 10, 31, 0, tzinfo=london),
        datetime(2027, 10, 31, 7, tzinfo=london),
        office_timezone="Europe/London",
    )
    # 00:00 to 08:00 local on that day is 9 real hours, despite reading as 8.
    assert "at most 8 hours" in rejected(
        datetime(2027, 10, 31, 0, tzinfo=london),
        datetime(2027, 10, 31, 8, tzinfo=london),
        office_timezone="Europe/London",
    )


def test_the_largest_supported_durations_compute_without_overflow() -> None:
    """MAX_BOOKING_DURATION_HOURS and MAX_BOOKING_MINUTES at their MRB-SEC-08 ceilings.

    No office hours or working days are set, so every earlier rule passes and both
    `timedelta(hours=87_600_000)` and `timedelta(minutes=87_600_000 * 60)` are computed.
    """
    until_9999 = datetime(9999, 12, 31, 0, 0, tzinfo=KUWAIT)  # the longest possible booking
    biggest = {
        "max_booking_duration_hours": 87_600_000,
        "max_booking_minutes": 87_600_000 * 60,
    }

    check(kw(SUNDAY, 10), until_9999, **biggest)  # accepted, no OverflowError


def test_the_largest_supported_advance_limit_computes_without_overflow() -> None:
    limit = {"max_advance_days": 36_500}
    check(kw(SUNDAY + timedelta(days=1), 10), kw(SUNDAY + timedelta(days=1), 11), **limit)

    day_after = SUNDAY + timedelta(days=36_501)  # proves `today + 36500 days` was computed
    assert "36500 days in advance" in rejected(kw(day_after, 10), kw(day_after, 11), **limit)

    # Headroom: still valid when "today" is the year 9899, not just for the current date.
    far_now = datetime(9899, 1, 1, 9, 0, tzinfo=KUWAIT)
    far_day = date(9899, 1, 2)
    validate_booking_time(kw(far_day, 10), kw(far_day, 11), make_settings(**limit), far_now)


def test_policy_maximum_and_technical_maximum_both_apply() -> None:
    # A stricter policy wins ...
    assert "120 minutes" in rejected(kw(SUNDAY, 10), kw(SUNDAY, 13), max_booking_minutes=120)
    # ... and a looser policy cannot lift the technical maximum: such a setting is
    # refused when the settings load (MRB-SEC-08), so it can never be in effect.
    with pytest.raises(ValidationError, match="longer than MAX_BOOKING_DURATION_HOURS allows"):
        make_settings(max_booking_minutes=600)


# --- Office hours -----------------------------------------------------------------

HOURS = {"office_open": "08:00", "office_close": "17:00"}


def test_booking_inside_office_hours_is_accepted() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 11), **HOURS)


def test_booking_may_use_the_first_and_last_slot_of_the_day() -> None:
    day = SUNDAY + timedelta(days=1)
    check(kw(day, 8), kw(day, 8, 30), **HOURS)
    check(kw(day, 16, 30), kw(day, 17), **HOURS)


@pytest.mark.parametrize(
    ("start_hour", "end_hour"),
    [(7, 9), (16, 18), (18, 19), (5, 6)],
)
def test_booking_outside_office_hours_is_rejected(start_hour: int, end_hour: int) -> None:
    day = SUNDAY + timedelta(days=1)
    message = rejected(kw(day, start_hour), kw(day, end_hour), **HOURS)

    assert "08:00 to 17:00" in message


def test_with_office_hours_a_booking_cannot_span_two_days() -> None:
    assert "single day" in rejected(kw(SUNDAY, 16), kw(SUNDAY + timedelta(days=1), 9), **HOURS)


# --- Working days -----------------------------------------------------------------

WEEK = {"working_days": "sun,mon,tue,wed,thu"}


def test_booking_on_a_working_day_is_accepted() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 11), **WEEK)


def test_booking_on_a_non_working_day_is_rejected() -> None:
    assert "Friday" in rejected(kw(FRIDAY, 10), kw(FRIDAY, 11), **WEEK)


def test_booking_running_into_a_non_working_day_is_rejected() -> None:
    thursday = FRIDAY - timedelta(days=1)

    assert "Friday" in rejected(kw(thursday, 23), kw(FRIDAY, 1), **WEEK)


def test_booking_ending_at_midnight_does_not_count_as_the_next_day() -> None:
    thursday = FRIDAY - timedelta(days=1)

    check(kw(thursday, 23), kw(FRIDAY, 0), **WEEK)


# --- Working-day check stays bounded however long a booking may be ---------------------

ALL_WEEK = {"working_days": "sun,mon,tue,wed,thu,fri,sat"}
# About 7,990 years: long enough that a booking until the year 9000 (about 61 million
# hours from NOW) passes the earlier duration check and reaches the working-day loop,
# yet well inside what timedelta can represent (about 2.4e10 hours).
HUGE_MAX_HOURS = {"max_booking_duration_hours": 70_000_000}
YEAR_9000 = datetime(9000, 1, 1, tzinfo=KUWAIT)  # local midnight, on the slot grid


def test_an_extremely_long_booking_checks_at_most_seven_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    real_is_working_day = rules.is_working_day

    def counting_is_working_day(day: date, settings: object) -> bool:
        nonlocal calls
        calls += 1
        return real_is_working_day(day, settings)

    monkeypatch.setattr(rules, "is_working_day", counting_is_working_day)
    assert YEAR_9000 - kw(SUNDAY, 10) < timedelta(hours=70_000_000)  # reaches the loop

    check(kw(SUNDAY, 10), YEAR_9000, **ALL_WEEK, **HUGE_MAX_HOURS)  # accepted

    assert calls == 7  # one per weekday, not one per day of the ~2.5 million touched


def test_a_long_booking_still_reports_its_earliest_non_working_day() -> None:
    four_weeks_later = kw(SUNDAY + timedelta(days=28), 10)

    message = rejected(kw(SUNDAY, 10), four_weeks_later, **WEEK, **HUGE_MAX_HOURS)

    assert message == f"{FRIDAY:%A %d %B %Y} is not a working day."  # Friday 06 November 2026


def test_a_booking_of_more_than_seven_days_is_accepted_when_every_day_is_a_working_day() -> None:
    ten_days_later = kw(SUNDAY + timedelta(days=10), 10)

    check(kw(SUNDAY, 10), ten_days_later, **ALL_WEEK, max_booking_duration_hours=24 * 11)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (kw(SUNDAY, 10), kw(SUNDAY, 11), None),  # one working day
        (kw(FRIDAY - timedelta(days=1), 23), kw(FRIDAY, 0), None),  # ends at midnight
        (
            kw(FRIDAY - timedelta(days=1), 23),
            kw(FRIDAY, 0, 30),
            "Friday 06 November 2026 is not a working day.",
        ),
        (kw(FRIDAY, 10), kw(FRIDAY, 11), "Friday 06 November 2026 is not a working day."),
    ],
    ids=["working-day", "ends-at-midnight", "runs-past-midnight", "non-working-day"],
)
def test_short_bookings_get_exactly_the_same_working_day_result(
    start: datetime, end: datetime, expected: str | None
) -> None:
    if expected is None:
        check(start, end, **WEEK)
    else:
        assert rejected(start, end, **WEEK) == expected


# --- Maximum duration and advance limit -------------------------------------------


def test_booking_up_to_the_maximum_duration_is_accepted() -> None:
    check(kw(SUNDAY, 10), kw(SUNDAY, 12), max_booking_minutes=120)


def test_booking_longer_than_the_maximum_duration_is_rejected() -> None:
    assert "120 minutes" in rejected(kw(SUNDAY, 10), kw(SUNDAY, 12, 30), max_booking_minutes=120)


def test_booking_on_the_last_allowed_day_is_accepted() -> None:
    day = SUNDAY + timedelta(days=14)

    check(kw(day, 23), kw(day, 23, 30), max_advance_days=14)


def test_booking_beyond_the_advance_limit_is_rejected() -> None:
    day = SUNDAY + timedelta(days=15)

    assert "14 days" in rejected(kw(day, 0), kw(day, 1), max_advance_days=14)


# --- Operating window -------------------------------------------------------------


def test_day_bounds_are_local_midnights() -> None:
    start, end = day_bounds(SUNDAY, KUWAIT)

    assert start == datetime(2026, 10, 31, 21, 0, tzinfo=UTC)  # Kuwait is UTC+3
    assert end - start == timedelta(hours=24)


def test_window_is_the_whole_day_when_no_office_hours_are_set() -> None:
    assert operating_window(SUNDAY, make_settings()) == day_bounds(SUNDAY, KUWAIT)


def test_window_follows_office_hours() -> None:
    assert operating_window(SUNDAY, make_settings(**HOURS)) == (kw(SUNDAY, 8), kw(SUNDAY, 17))


def test_there_is_no_window_on_a_non_working_day() -> None:
    assert operating_window(FRIDAY, make_settings(**WEEK)) is None
    assert operating_window(SUNDAY, make_settings(**WEEK)) is not None


# --- Free and booked intervals ----------------------------------------------------

WINDOW = (kw(SUNDAY, 8), kw(SUNDAY, 17))


def booking(start: datetime, end: datetime) -> Booking:
    return Booking(id=uuid.uuid4(), start_at=start, end_at=end)


def shape(intervals: list) -> list[tuple[str, str, str]]:
    return [(f"{i.start_at:%H:%M}", f"{i.end_at:%H:%M}", i.status) for i in intervals]


def test_empty_day_is_one_free_interval() -> None:
    assert shape(build_intervals(WINDOW, [])) == [("08:00", "17:00", "free")]


def test_bookings_split_the_day_into_free_and_booked_intervals() -> None:
    bookings = [booking(kw(SUNDAY, 9), kw(SUNDAY, 10)), booking(kw(SUNDAY, 13), kw(SUNDAY, 14, 30))]

    intervals = build_intervals(WINDOW, bookings)

    assert shape(intervals) == [
        ("08:00", "09:00", "free"),
        ("09:00", "10:00", "booked"),
        ("10:00", "13:00", "free"),
        ("13:00", "14:30", "booked"),
        ("14:30", "17:00", "free"),
    ]
    assert intervals[1].booking_id == bookings[0].id
    assert intervals[0].booking_id is None


def test_back_to_back_bookings_leave_no_gap() -> None:
    bookings = [booking(kw(SUNDAY, 8), kw(SUNDAY, 9)), booking(kw(SUNDAY, 9), kw(SUNDAY, 10))]

    assert shape(build_intervals(WINDOW, bookings)) == [
        ("08:00", "09:00", "booked"),
        ("09:00", "10:00", "booked"),
        ("10:00", "17:00", "free"),
    ]


def test_fully_booked_day_has_no_free_interval() -> None:
    assert shape(build_intervals(WINDOW, [booking(*WINDOW)])) == [("08:00", "17:00", "booked")]


def test_booking_from_the_previous_day_is_clipped_to_the_window() -> None:
    window = day_bounds(SUNDAY, KUWAIT)
    overnight = booking(kw(SUNDAY - timedelta(days=1), 22), kw(SUNDAY, 2))

    assert shape(build_intervals(window, [overnight])) == [
        ("00:00", "02:00", "booked"),
        ("02:00", "00:00", "free"),
    ]


def test_booking_outside_the_window_is_ignored() -> None:
    early = booking(kw(SUNDAY, 6), kw(SUNDAY, 7))

    assert shape(build_intervals(WINDOW, [early])) == [("08:00", "17:00", "free")]
