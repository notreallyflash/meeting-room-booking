"""Adversarial checks added for deployment readiness.

They complement the existing suites (test_bookings_api, test_registration,
test_auth, test_availability_api) with attacks those do not already cover. All
run against the isolated test database with fake accounts.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, Employee
from tests.conftest import (
    KUWAIT,
    TEST_PASSWORD,
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
    SettingsSetter,
    at,
    iso,
)
from tests.test_registration import COMPLETE, LOGIN, REGISTER, REGISTRATION, RecordingMailer

BOOKINGS = "/api/v1/bookings"
AVAILABILITY = "/api/v1/availability"

A_EMAIL = "employee.a@example.com"
B_EMAIL = "employee.b@example.com"
PRIVATE = "Private: salary review for <b>Layla</b>"


def booking_body(start: datetime, end: datetime, **extra: object) -> dict[str, object]:
    return {"title": "Planning", "start_at": iso(start), "end_at": iso(end), **extra}


@pytest.fixture
async def two(make_employee: EmployeeFactory, make_client: ClientFactory):
    """Employee A and B, each signed in from their own 'browser'."""
    a = await make_employee(email=A_EMAIL, full_name="Employee A")
    b = await make_employee(email=B_EMAIL, full_name="Employee B")
    return a, b, await make_client(A_EMAIL), await make_client(B_EMAIL)


# --- Booking IDOR and privacy -----------------------------------------------------------


async def test_b_cannot_read_change_or_cancel_a_booking_of_a(
    two, make_booking: BookingFactory, db: AsyncSession
) -> None:
    a, _b, _as_a, as_b = two
    booking = await make_booking(a, at(10), at(11), title="A's meeting", description=PRIVATE)
    url = f"{BOOKINGS}/{booking.id}"

    view = await as_b.get(url)
    cancel = await as_b.delete(url)
    # No update operation exists for anyone; tampering methods are refused outright.
    put = await as_b.put(url, json=booking_body(at(12), at(13)))
    patch = await as_b.patch(url, json={"status": "cancelled"})
    post = await as_b.post(url, json={"status": "cancelled"})

    assert (view.status_code, view.json()) == (404, {"detail": "Booking not found"})
    assert (cancel.status_code, cancel.json()) == (404, {"detail": "Booking not found"})
    assert put.status_code == patch.status_code == post.status_code == 405
    for response in (view, cancel, put, patch, post):
        assert PRIVATE not in response.text
    await db.refresh(booking)
    assert booking.status == "confirmed"  # server-side check, whatever the UI shows
    assert booking.start_at == at(10).astimezone(UTC)


async def test_a_sees_their_own_description_and_b_sees_only_the_shared_fields(
    two, make_booking: BookingFactory
) -> None:
    a, _b, as_a, as_b = two
    booking = await make_booking(a, at(10), at(11), title="A's meeting", description=PRIVATE)
    day = at(10).date().isoformat()

    own = await as_a.get(f"{BOOKINGS}/{booking.id}")
    schedule_b = await as_b.get(AVAILABILITY, params={"date": day})

    assert own.json()["description"] == PRIVATE
    assert schedule_b.status_code == 200
    (seen,) = schedule_b.json()["bookings"]
    # Exactly what the product shares with colleagues: title, time and the booker's name.
    assert set(seen) == {"id", "title", "start_at", "end_at", "booked_by", "is_mine"}
    assert (seen["booked_by"], seen["is_mine"]) == ("Employee A", False)
    assert PRIVATE not in schedule_b.text and "salary" not in schedule_b.text
    assert A_EMAIL not in schedule_b.text


async def test_my_bookings_never_lists_another_employees_booking(
    two, make_booking: BookingFactory
) -> None:
    a, _b, _as_a, as_b = two
    await make_booking(a, at(10), at(11), description=PRIVATE)
    for scope in ("upcoming", "past"):
        response = await as_b.get(f"{BOOKINGS}/mine", params={"scope": scope})
        assert response.json() == []


async def test_html_in_titles_is_stored_and_returned_as_plain_text(two) -> None:
    _a, _b, as_a, as_b = two
    title = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
    created = await as_a.post(BOOKINGS, json=booking_body(at(10), at(11), title=title))
    seen = await as_b.get(AVAILABILITY, params={"date": at(10).date().isoformat()})

    assert created.status_code == 201
    assert created.json()["title"] == title  # unchanged text; React renders it as text
    assert seen.headers["content-type"] == "application/json"
    assert seen.headers["x-content-type-options"] == "nosniff"


# --- Registration links --------------------------------------------------------------------


async def test_replaying_a_used_link_never_changes_the_password(
    client: AsyncClient, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    from app.mail import get_mailer
    from app.main import app

    use_settings(**REGISTRATION)
    recorder = RecordingMailer()
    app.dependency_overrides[get_mailer] = lambda: recorder
    try:
        await client.post(REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"})
        token = recorder.link_token()
        first = await client.post(COMPLETE, json={"token": token, "password": "first-password-123"})
        # The same link again (second click, refresh and resubmit, browser back).
        again = await client.post(COMPLETE, json={"token": token, "password": "attacker-pass-456"})
    finally:
        app.dependency_overrides.pop(get_mailer, None)

    assert first.status_code == 201
    assert again.status_code == 400
    old = await client.post(
        LOGIN, json={"email": "sara@example.com", "password": "first-password-123"}
    )
    new = await client.post(
        LOGIN, json={"email": "sara@example.com", "password": "attacker-pass-456"}
    )
    assert (old.status_code, new.status_code) == (200, 401)
    count = await db.scalar(text("SELECT count(*) FROM employees WHERE email = 'sara@example.com'"))
    assert count == 1


# --- Unverified accounts and email normalisation ------------------------------------------------


async def test_asking_to_register_creates_nothing_that_can_sign_in(
    client: AsyncClient, use_settings: SettingsSetter, db: AsyncSession
) -> None:
    """There is no 'unverified account' state: no row exists until the link is used."""
    from app.mail import get_mailer
    from app.main import app

    use_settings(**REGISTRATION)
    app.dependency_overrides[get_mailer] = lambda: RecordingMailer()
    try:
        await client.post(REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"})
    finally:
        app.dependency_overrides.pop(get_mailer, None)

    login = await client.post(LOGIN, json={"email": "sara@example.com", "password": TEST_PASSWORD})
    unknown = await client.post(LOGIN, json={"email": "nobody@example.com", "password": "x" * 12})
    assert await db.scalar(select(Employee).where(Employee.email == "sara@example.com")) is None
    # The same generic answer as for any unknown address: nothing about the request leaks.
    assert login.status_code == unknown.status_code == 401
    assert login.json() == unknown.json() == {"detail": "Invalid email or password"}


async def test_registering_an_existing_address_in_other_case_creates_no_duplicate(
    client: AsyncClient,
    use_settings: SettingsSetter,
    make_employee: EmployeeFactory,
    db: AsyncSession,
) -> None:
    from app.mail import get_mailer
    from app.main import app

    await make_employee(email="layla@example.com")
    use_settings(**REGISTRATION)
    recorder = RecordingMailer()
    app.dependency_overrides[get_mailer] = lambda: recorder
    try:
        response = await client.post(
            REGISTER, json={"full_name": "Layla Two", "email": "  LAYLA@Example.COM  "}
        )
    finally:
        app.dependency_overrides.pop(get_mailer, None)

    assert response.status_code == 202
    (sent,) = recorder.sent
    assert sent.to == "layla@example.com"
    assert "already exists" in sent.body and "/register/complete" not in sent.body
    count = await db.scalar(
        text("SELECT count(*) FROM employees WHERE lower(email) = 'layla@example.com'")
    )
    assert count == 1


@pytest.mark.parametrize(
    "typed", ["LAYLA@EXAMPLE.COM", "  layla@example.com\t", "Layla@Example.Com "]
)
async def test_login_accepts_any_case_and_surrounding_space(
    client: AsyncClient, make_employee: EmployeeFactory, typed: str
) -> None:
    await make_employee(email="layla@example.com")
    response = await client.post(LOGIN, json={"email": typed, "password": TEST_PASSWORD})
    assert response.status_code == 200


async def test_the_database_itself_refuses_mixed_case_emails(db: AsyncSession) -> None:
    db.add(Employee(email="Mixed@Example.com", full_name="X", password_hash=None))
    with pytest.raises(IntegrityError, match="email_lowercase"):
        await db.commit()
    await db.rollback()


# --- Booking time boundaries ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("18:37", "19:07"),
        ("18:30", "18:42"),
        ("18:15", "19:00"),
        ("18:30:01", "19:00"),
        ("18:30:00.000001", "19:00"),
        ("18:30", "19:00:00.5"),
    ],
)
async def test_off_grid_times_are_rejected_by_the_server(two, start: str, end: str) -> None:
    _a, _b, as_a, _as_b = two
    day = at(0).date().isoformat()
    response = await as_a.post(
        BOOKINGS,
        json={"title": "x", "start_at": f"{day}T{start}+03:00", "end_at": f"{day}T{end}+03:00"},
    )
    assert response.status_code == 422
    assert "30-minute boundaries" in response.json()["detail"]


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        # Other offsets are converted to Kuwait time before the grid check.
        ("T15:30:00Z", "T16:00:00Z", 201),  # 18:30-19:00 Kuwait
        ("T21:00:00+05:30", "T21:30:00+05:30", 201),  # 18:30-19:00 Kuwait
        ("T18:30:00+03:15", "T19:00:00+03:15", 422),  # 18:15-18:45 Kuwait: off the grid
    ],
)
async def test_the_grid_is_checked_in_kuwait_time_whatever_offset_is_sent(
    two, start: str, end: str, expected: int
) -> None:
    _a, _b, as_a, _as_b = two
    day = at(0).date().isoformat()
    response = await as_a.post(
        BOOKINGS, json={"title": "x", "start_at": day + start, "end_at": day + end}
    )
    assert response.status_code == expected, response.text


@pytest.mark.parametrize(
    "fields",
    [
        {"start_at": "2030-01-01T10:00:00", "end_at": "2030-01-01T10:30:00"},  # no offset
        {"start_at": "not-a-time", "end_at": "2030-01-01T10:30:00+03:00"},
        {"start_at": "2030-02-30T10:00:00+03:00", "end_at": "2030-02-30T10:30:00+03:00"},
        {"start_at": "2030-01-01T10:00:00+03:00"},  # end missing
        {"end_at": "2030-01-01T10:30:00+03:00"},  # start missing
        {"start_at": None, "end_at": None},
    ],
)
async def test_invalid_or_missing_timestamps_are_rejected(two, fields: dict) -> None:
    _a, _b, as_a, _as_b = two
    response = await as_a.post(BOOKINGS, json={"title": "x", **fields})
    assert response.status_code == 422


async def test_a_unix_timestamp_is_read_as_utc_and_still_checked(two) -> None:
    """Finding (LOW): Pydantic also accepts epoch seconds, as UTC. The grid, past-time and
    overlap rules still apply to the converted value, so it opens no bypass."""
    _a, _b, as_a, _as_b = two
    on_grid = int(at(10).timestamp())
    off_grid = on_grid + 7 * 60
    ok = await as_a.post(
        BOOKINGS, json={"title": "x", "start_at": on_grid, "end_at": iso(at(10, 30))}
    )
    bad = await as_a.post(
        BOOKINGS, json={"title": "x", "start_at": off_grid, "end_at": iso(at(11))}
    )
    assert ok.status_code == 201
    assert ok.json()["start_at"] == iso(at(10))
    assert bad.status_code == 422


@pytest.mark.parametrize(
    ("start", "end"), [((10, 0), (10, 0)), ((11, 0), (10, 0)), ((11, 0), (10, 30))]
)
async def test_empty_and_negative_intervals_are_rejected(two, start, end) -> None:
    _a, _b, as_a, _as_b = two
    response = await as_a.post(BOOKINGS, json=booking_body(at(*start), at(*end)))
    assert response.status_code == 422
    assert response.json()["detail"] == "end_at must be after start_at."


async def test_a_slot_that_passed_while_the_tab_was_open_is_rejected(two) -> None:
    """The page offered the slot earlier; by the time it is submitted it has started."""
    _a, _b, as_a, _as_b = two
    now = datetime.now(KUWAIT)
    started = now.replace(minute=0 if now.minute < 30 else 30, second=0, microsecond=0)
    response = await as_a.post(
        BOOKINGS, json=booking_body(started, started + timedelta(minutes=30))
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Bookings cannot start in the past."


async def test_the_last_slot_of_the_day_ends_at_midnight_and_belongs_to_that_day_only(
    two,
) -> None:
    _a, _b, as_a, as_b = two
    late = await as_a.post(BOOKINGS, json=booking_body(at(23, 30), at(0, 0, day=1)))
    early = await as_b.post(BOOKINGS, json=booking_body(at(0, 0, day=1), at(0, 30, day=1)))
    that_day = await as_a.get(AVAILABILITY, params={"date": at(12).date().isoformat()})
    next_day = await as_a.get(AVAILABILITY, params={"date": at(12, day=1).date().isoformat()})

    assert late.status_code == 201, late.text
    assert late.json()["end_at"] == iso(at(0, 0, day=1))  # 00:00+03:00 the next date
    assert early.status_code == 201  # adjacent, not overlapping (half-open intervals)
    assert [b["title"] for b in that_day.json()["bookings"]] == ["Planning"]
    assert that_day.json()["intervals"][-1] == {
        "start_at": iso(at(23, 30)),
        "end_at": iso(at(0, 0, day=1)),
        "status": "booked",
        "booking_id": late.json()["id"],
    }
    # The next day shows only its own 00:00 booking, not the one that ended at midnight.
    assert [b["start_at"] for b in next_day.json()["bookings"]] == [iso(at(0, 0, day=1))]


async def test_an_overnight_booking_blocks_both_days(two) -> None:
    _a, _b, as_a, as_b = two
    overnight = await as_a.post(BOOKINGS, json=booking_body(at(23, 0), at(1, 0, day=1)))
    clash = await as_b.post(BOOKINGS, json=booking_body(at(0, 30, day=1), at(1, 30, day=1)))
    assert overnight.status_code == 201
    assert clash.status_code == 409


async def test_far_future_bookings_have_no_policy_limit_but_never_crash(two) -> None:
    """No advance-booking horizon is configured (MAX_ADVANCE_DAYS unset): reported, not invented."""
    _a, _b, as_a, _as_b = two
    year_2099 = await as_a.post(
        BOOKINGS,
        json={
            "title": "x",
            "start_at": "2099-06-01T10:00:00+03:00",
            "end_at": "2099-06-01T10:30:00+03:00",
        },
    )
    year_9999 = await as_a.post(
        BOOKINGS,
        json={
            "title": "x",
            "start_at": "9999-12-31T22:00:00+03:00",
            "end_at": "9999-12-31T22:30:00+03:00",
        },
    )
    assert year_2099.status_code == 201
    assert year_9999.status_code in (201, 422)  # a clean answer, never a 500


async def test_different_employees_racing_for_one_slot_get_exactly_one_booking(
    two, db: AsyncSession
) -> None:
    _a, _b, as_a, as_b = two
    body = booking_body(at(14), at(15))
    responses = await asyncio.gather(*(c.post(BOOKINGS, json=body) for c in (as_a, as_b) * 4))

    codes = sorted(r.status_code for r in responses)
    assert codes == [201] + [409] * 7
    rows = await db.scalar(
        select(text("count(*)")).select_from(Booking).where(Booking.status == "confirmed")
    )
    assert rows == 1


async def test_a_double_clicked_submission_creates_one_booking(two, db: AsyncSession) -> None:
    _a, _b, as_a, _as_b = two
    body = booking_body(at(16), at(16, 30))
    first, second = await asyncio.gather(
        as_a.post(BOOKINGS, json=body), as_a.post(BOOKINGS, json=body)
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409]
