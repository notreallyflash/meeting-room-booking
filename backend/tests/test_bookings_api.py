"""Creating, listing, viewing and cancelling bookings through the API."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bookings import service
from app.models import Booking, Employee
from app.rooms import HQ_ROOM_ID
from tests.conftest import (
    KUWAIT,
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
    SettingsSetter,
    at,
    iso,
)

BOOKINGS = "/api/v1/bookings"
MINE = "/api/v1/bookings/mine"
CONFLICT = {"detail": "The room is already booked for some or all of that time."}
NOT_FOUND = {"detail": "Booking not found"}
NOT_AUTHENTICATED = {"detail": "Not authenticated"}


def payload(start_hour: float = 10, end_hour: float = 11, **extra: object) -> dict[str, object]:
    def when(hour: float) -> str:
        return iso(at(int(hour), int(hour % 1 * 60)))

    return {
        "title": "Team sync",
        "start_at": when(start_hour),
        "end_at": when(end_hour),
        **extra,
    }


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee()


@pytest.fixture
async def omar(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email="omar@example.com", full_name="Omar Test")


@pytest.fixture
async def as_layla(make_client: ClientFactory, layla: Employee) -> AsyncClient:
    return await make_client(logged_in_as=layla.email)


@pytest.fixture
async def as_omar(make_client: ClientFactory, omar: Employee) -> AsyncClient:
    return await make_client(logged_in_as=omar.email)


async def count_bookings(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Booking))


# --- Create ---------------------------------------------------------------------


async def test_booking_is_created_for_the_logged_in_employee(
    as_layla: AsyncClient, layla: Employee, db: AsyncSession
) -> None:
    response = await as_layla.post(
        BOOKINGS, json=payload(description="  Quarterly planning  ", title="  Team sync ")
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Team sync"
    assert body["description"] == "Quarterly planning"
    assert body["status"] == "confirmed"
    assert set(body) == {
        "id",
        "title",
        "description",
        "start_at",
        "end_at",
        "status",
        "created_at",
        "updated_at",
        "room_id",
        "attendee_count",
        "calendar_sync",
        "cancelled_by_office",
        "cancel_reason",
        "has_workspace",
    }
    assert (body["cancelled_by_office"], body["cancel_reason"]) == (False, None)
    assert body["calendar_sync"] == "disabled"  # Google Calendar sync is off in tests
    # A V1 request (no room, no attendee count) books the HQ room, with no count.
    assert (body["room_id"], body["attendee_count"]) == (str(HQ_ROOM_ID), None)
    stored = await db.get(Booking, uuid.UUID(body["id"]))
    assert stored.employee_id == layla.id
    assert (stored.room_id, stored.attendee_count) == (HQ_ROOM_ID, None)


async def test_every_booking_response_carries_the_room_and_attendee_count(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory
) -> None:
    """Create, both lists, details and cancel all return the two fields, as stored."""
    # at() counts from base_day(), a week ahead: day=-9 ended two days ago, and day=1
    # starts eight days from now, so each booking is in its scope whenever this runs.
    ended = await make_booking(layla, at(10, day=-9), at(11, day=-9), title="Ended")
    future = {"start_at": iso(at(10, day=1)), "end_at": iso(at(11, day=1))}
    created = (await as_layla.post(BOOKINGS, json=payload(**future))).json()
    expected = {"room_id": str(HQ_ROOM_ID), "attendee_count": None}

    upcoming = (await as_layla.get(MINE)).json()
    past = (await as_layla.get(MINE, params={"scope": "past"})).json()  # before any cancel
    details = (await as_layla.get(f"{BOOKINGS}/{created['id']}")).json()
    cancelled = (await as_layla.delete(f"{BOOKINGS}/{created['id']}")).json()

    assert [b["id"] for b in upcoming] == [created["id"]]
    assert [(b["id"], b["status"]) for b in past] == [(str(ended.id), "confirmed")]
    assert (details["id"], cancelled["id"]) == (created["id"], created["id"])
    assert cancelled["status"] == "cancelled"
    for body in (created, upcoming[0], past[0], details, cancelled):
        assert {key: body[key] for key in expected} == expected


async def test_times_are_stored_in_utc_and_returned_in_office_time(
    as_layla: AsyncClient, db: AsyncSession
) -> None:
    start_utc = at(10).astimezone(UTC)
    request = payload() | {
        "start_at": start_utc.isoformat().replace("+00:00", "Z"),
        "end_at": (start_utc + timedelta(hours=1)).isoformat(),
    }

    body = (await as_layla.post(BOOKINGS, json=request)).json()

    assert body["start_at"] == iso(at(10))  # 10:00+03:00
    assert body["start_at"].endswith("+03:00")
    stored = await db.scalar(select(Booking))
    assert stored.start_at == at(10)
    assert stored.start_at.utcoffset() == timedelta(0)


async def test_description_is_optional(as_layla: AsyncClient) -> None:
    response = await as_layla.post(BOOKINGS, json=payload())

    assert response.status_code == 201
    assert response.json()["description"] is None


async def test_unauthenticated_booking_is_rejected(client: AsyncClient, db: AsyncSession) -> None:
    response = await client.post(BOOKINGS, json=payload())

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED
    assert await count_bookings(db) == 0


async def test_client_cannot_choose_the_employee_or_status(
    as_layla: AsyncClient, omar: Employee, db: AsyncSession
) -> None:
    for extra in (
        {"employee_id": str(omar.id)},
        {"status": "cancelled"},
        {"id": str(uuid.uuid4())},
    ):
        response = await as_layla.post(BOOKINGS, json=payload(**extra))
        assert response.status_code == 422

    assert await count_bookings(db) == 0


@pytest.mark.parametrize(
    "change",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "x" * 201},
        {"title": None},
        {"description": "x" * 2001},
        {"start_at": "not-a-date"},
        {"start_at": "2030-01-01T10:00:00"},  # no UTC offset: ambiguous, so refused
    ],
)
async def test_malformed_fields_are_rejected(
    as_layla: AsyncClient, change: dict[str, object]
) -> None:
    response = await as_layla.post(BOOKINGS, json=payload() | change)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"title": "Team\x00sync"},
        {"title": "\x00"},
        {"description": "Agenda\x00notes"},
    ],
    ids=["title", "title-only-nul", "description"],
)
async def test_nul_characters_are_rejected_before_the_database(
    as_layla: AsyncClient, db: AsyncSession, change: dict[str, object]
) -> None:
    # PostgreSQL text cannot store NUL; without this check the insert failed with a 500.
    response = await as_layla.post(BOOKINGS, json=payload() | change)

    assert response.status_code == 422
    field = next(iter(change))
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert "NUL" in response.json()["detail"][0]["msg"]
    assert await db.scalar(select(func.count()).select_from(Booking)) == 0


async def test_ordinary_text_including_unicode_is_still_accepted(as_layla: AsyncClient) -> None:
    fields = {"title": "اجتماع الفريق – Q4 ✓", "description": "Line one\nLine two\ttabbed"}

    response = await as_layla.post(BOOKINGS, json=payload() | fields)

    assert response.status_code == 201
    assert response.json()["title"] == fields["title"]
    assert response.json()["description"] == fields["description"]


async def test_missing_title_is_rejected(as_layla: AsyncClient) -> None:
    request = payload()
    del request["title"]

    assert (await as_layla.post(BOOKINGS, json=request)).status_code == 422


@pytest.mark.parametrize(("start_hour", "end_hour"), [(11, 10), (10, 10)])
async def test_invalid_time_range_is_rejected_with_a_clear_message(
    as_layla: AsyncClient, start_hour: int, end_hour: int
) -> None:
    response = await as_layla.post(BOOKINGS, json=payload(start_hour, end_hour))

    assert response.status_code == 422
    assert response.json() == {"detail": "end_at must be after start_at."}


async def test_past_booking_is_rejected(as_layla: AsyncClient, db: AsyncSession) -> None:
    request = payload() | {"start_at": iso(at(10, day=-8)), "end_at": iso(at(11, day=-8))}

    response = await as_layla.post(BOOKINGS, json=request)

    assert response.status_code == 422
    assert response.json() == {"detail": "Bookings cannot start in the past."}
    assert await count_bookings(db) == 0


@pytest.mark.parametrize(
    ("start_at", "end_at"),
    [
        ("0001-01-01T00:00:00+00:00", "0001-01-01T01:00:00+00:00"),
        ("9999-12-31T22:00:00+00:00", "9999-12-31T23:30:00+00:00"),
        ("0001-01-01T00:00:00+14:00", "9999-12-31T23:30:00-12:00"),
    ],
)
async def test_extreme_datetimes_are_rejected_cleanly(
    as_layla: AsyncClient, db: AsyncSession, start_at: str, end_at: str
) -> None:
    response = await as_layla.post(
        BOOKINGS, json={"title": "Edge", "start_at": start_at, "end_at": end_at}
    )

    assert response.status_code == 422
    assert await count_bookings(db) == 0


async def test_booking_off_the_slot_grid_is_rejected(as_layla: AsyncClient) -> None:
    response = await as_layla.post(BOOKINGS, json=payload(10.25, 11))

    assert response.status_code == 422
    assert "30-minute boundaries" in response.json()["detail"]


async def test_slot_increment_follows_configuration(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(slot_minutes=15)

    assert (await as_layla.post(BOOKINGS, json=payload(10.25, 10.5))).status_code == 201


async def test_booking_outside_operating_hours_is_rejected(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(office_open="08:00", office_close="17:00")

    too_early = await as_layla.post(BOOKINGS, json=payload(7, 9))
    too_late = await as_layla.post(BOOKINGS, json=payload(16.5, 17.5))
    inside = await as_layla.post(BOOKINGS, json=payload(16.5, 17))

    assert too_early.status_code == 422
    assert "08:00 to 17:00" in too_early.json()["detail"]
    assert too_late.status_code == 422
    assert inside.status_code == 201


async def test_booking_on_a_non_working_day_is_rejected(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[at(10).weekday()]
    use_settings(working_days="tue" if weekday == "mon" else "mon")  # any day but the test day

    response = await as_layla.post(BOOKINGS, json=payload())

    assert response.status_code == 422
    assert "not a working day" in response.json()["detail"]


async def test_booking_longer_than_the_maximum_is_rejected(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(max_booking_minutes=60)

    assert (await as_layla.post(BOOKINGS, json=payload(10, 11.5))).status_code == 422
    assert (await as_layla.post(BOOKINGS, json=payload(10, 11))).status_code == 201


async def test_booking_up_to_the_technical_maximum_is_created(
    as_layla: AsyncClient, db: AsyncSession
) -> None:
    within = await as_layla.post(BOOKINGS, json=payload(8, 12))
    exactly = await as_layla.post(BOOKINGS, json=payload(12, 20))  # 8 h, the default

    assert within.status_code == 201
    assert exactly.status_code == 201
    assert await count_bookings(db) == 2


async def test_booking_over_the_technical_maximum_is_rejected_and_not_stored(
    as_layla: AsyncClient, db: AsyncSession
) -> None:
    response = await as_layla.post(BOOKINGS, json=payload(9, 17.5))  # 8 h 30

    assert response.status_code == 422
    assert response.json() == {"detail": "A booking can be at most 8 hours long."}
    assert await count_bookings(db) == 0


async def test_technical_maximum_follows_configuration(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(max_booking_duration_hours=2)

    too_long = await as_layla.post(BOOKINGS, json=payload(10, 12.5))
    assert too_long.status_code == 422
    assert too_long.json() == {"detail": "A booking can be at most 2 hours long."}
    assert (await as_layla.post(BOOKINGS, json=payload(10, 12))).status_code == 201


async def test_overlap_rules_still_apply_to_maximum_length_bookings(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    assert (await as_layla.post(BOOKINGS, json=payload(9, 17))).status_code == 201

    overlapping = await as_omar.post(BOOKINGS, json=payload(16.5, 18))
    back_to_back = await as_omar.post(BOOKINGS, json=payload(17, 18))

    assert overlapping.status_code == 409
    assert overlapping.json() == CONFLICT
    assert back_to_back.status_code == 201  # [start, end) still allows touching bookings


async def test_a_rejected_overlong_booking_does_not_block_the_room(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    assert (await as_layla.post(BOOKINGS, json=payload(8, 20))).status_code == 422

    assert (await as_omar.post(BOOKINGS, json=payload(10, 11))).status_code == 201


async def test_booking_too_far_ahead_is_rejected(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(max_advance_days=3)  # the test day is 7 days ahead

    response = await as_layla.post(BOOKINGS, json=payload())

    assert response.status_code == 422
    assert "3 days in advance" in response.json()["detail"]


# --- Overlaps ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start_hour", "end_hour"),
    [
        (10, 11),  # identical
        (10.5, 11.5),  # starts inside
        (9.5, 10.5),  # ends inside
        (10.5, 11),  # contained
        (9, 13),  # contains
    ],
)
async def test_overlapping_booking_is_rejected_with_409(
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    db: AsyncSession,
    start_hour: float,
    end_hour: float,
) -> None:
    await as_layla.post(BOOKINGS, json=payload(10, 12))

    response = await as_omar.post(BOOKINGS, json=payload(start_hour, end_hour))

    assert response.status_code == 409
    assert response.json() == CONFLICT
    assert await count_bookings(db) == 1


async def test_employee_cannot_overlap_their_own_booking(as_layla: AsyncClient) -> None:
    await as_layla.post(BOOKINGS, json=payload(10, 12))

    assert (await as_layla.post(BOOKINGS, json=payload(11, 13))).status_code == 409


async def test_adjacent_bookings_are_accepted(
    as_layla: AsyncClient, as_omar: AsyncClient, db: AsyncSession
) -> None:
    middle = await as_layla.post(BOOKINGS, json=payload(10, 11))
    before = await as_omar.post(BOOKINGS, json=payload(9, 10))  # ends when the first starts
    after = await as_omar.post(BOOKINGS, json=payload(11, 12))  # starts when the first ends

    assert [middle.status_code, before.status_code, after.status_code] == [201, 201, 201]
    assert await count_bookings(db) == 3


async def test_conflict_response_does_not_reveal_the_other_booking(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    await as_layla.post(BOOKINGS, json=payload(title="Confidential review"))

    response = await as_omar.post(BOOKINGS, json=payload())

    assert "Confidential" not in response.text
    assert "Layla" not in response.text


async def test_database_constraint_rejects_overlap_even_if_the_application_check_misses_it(
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulates the race the application check cannot see: it reports 'free' every time."""

    async def always_free(*args: object) -> bool:
        return False

    monkeypatch.setattr(service, "has_conflict", always_free)
    await as_layla.post(BOOKINGS, json=payload(10, 12))

    response = await as_omar.post(BOOKINGS, json=payload(11, 13))

    assert response.status_code == 409
    assert response.json() == CONFLICT
    assert await count_bookings(db) == 1


async def test_concurrent_requests_for_the_same_slot_create_exactly_one_booking(
    as_layla: AsyncClient, as_omar: AsyncClient, db: AsyncSession
) -> None:
    requests = [
        client.post(BOOKINGS, json=payload(10, 11))
        for client in (as_layla, as_omar)
        for _ in range(6)
    ]

    responses = await asyncio.gather(*requests)

    assert sorted(r.status_code for r in responses) == [201] + [409] * 11
    assert await count_bookings(db) == 1


async def test_concurrent_overlapping_requests_never_double_book_without_the_application_check(
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Twelve simultaneous, mutually overlapping requests with only the database to stop them."""

    async def always_free(*args: object) -> bool:
        return False

    monkeypatch.setattr(service, "has_conflict", always_free)
    windows = [(10, 12), (11, 13), (10.5, 11.5), (11.5, 12.5), (9, 11.5), (11, 11.5)]
    requests = [
        client.post(BOOKINGS, json=payload(start, end))
        for client in (as_layla, as_omar)
        for start, end in windows
    ]

    responses = await asyncio.gather(*requests)

    assert {r.status_code for r in responses} == {201, 409}
    confirmed = list(await db.scalars(select(Booking).order_by(Booking.start_at)))
    assert len(confirmed) == sum(r.status_code == 201 for r in responses)
    for earlier, later in zip(confirmed, confirmed[1:], strict=False):
        assert earlier.end_at <= later.start_at


# --- Cancellation -----------------------------------------------------------------


async def test_employee_can_cancel_their_own_booking(
    as_layla: AsyncClient, db: AsyncSession
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()

    response = await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["id"] == created["id"]
    stored = await db.scalar(select(Booking))  # soft cancel: the row is still there
    assert stored.status == "cancelled"
    assert stored.updated_at > stored.created_at


async def test_cancelled_booking_frees_the_slot(
    as_layla: AsyncClient, as_omar: AsyncClient, db: AsyncSession
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()
    assert (await as_omar.post(BOOKINGS, json=payload())).status_code == 409

    await as_layla.delete(f"{BOOKINGS}/{created['id']}")
    response = await as_omar.post(BOOKINGS, json=payload())

    assert response.status_code == 201
    assert await count_bookings(db) == 2  # one cancelled, one confirmed


async def test_cancelling_twice_succeeds_and_changes_nothing(as_layla: AsyncClient) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()
    first = await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    second = await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert second.status_code == 200
    assert second.json() == first.json()


async def test_cancelling_again_does_not_disturb_a_new_booking_in_the_slot(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()
    await as_layla.delete(f"{BOOKINGS}/{created['id']}")
    replacement = (await as_omar.post(BOOKINGS, json=payload())).json()

    await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert (await as_omar.get(f"{BOOKINGS}/{replacement['id']}")).json()["status"] == "confirmed"


async def test_employee_cannot_cancel_another_employees_booking(
    as_layla: AsyncClient, as_omar: AsyncClient, db: AsyncSession
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()

    response = await as_omar.delete(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert (await db.scalar(select(Booking))).status == "confirmed"


async def test_cancelling_a_missing_booking_returns_404(as_layla: AsyncClient) -> None:
    response = await as_layla.delete(f"{BOOKINGS}/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


async def test_cancelling_requires_authentication(
    as_layla: AsyncClient, client: AsyncClient, db: AsyncSession
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()

    response = await client.delete(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 401
    assert (await db.scalar(select(Booking))).status == "confirmed"


async def test_a_booking_that_has_ended_cannot_be_cancelled(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory
) -> None:
    ended = await make_booking(layla, at(10, day=-8), at(11, day=-8))

    response = await as_layla.delete(f"{BOOKINGS}/{ended.id}")

    assert response.status_code == 409
    assert "already ended" in response.json()["detail"]


async def test_a_booking_in_progress_can_be_cancelled(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory
) -> None:
    now = datetime.now(KUWAIT)
    running = await make_booking(layla, now - timedelta(minutes=10), now + timedelta(minutes=20))

    response = await as_layla.delete(f"{BOOKINGS}/{running.id}")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


# --- Details ----------------------------------------------------------------------


async def test_employee_can_view_their_own_booking(as_layla: AsyncClient) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload(description="Agenda attached"))).json()

    response = await as_layla.get(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 200
    # The same booking, with its Google Calendar state (sync is off in these tests).
    assert response.json() == created
    assert created["calendar_sync"] == "disabled"


async def test_employee_cannot_view_another_employees_booking(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload(description="Private notes"))).json()

    response = await as_omar.get(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert "Private notes" not in response.text


async def test_missing_booking_returns_404(as_layla: AsyncClient) -> None:
    response = await as_layla.get(f"{BOOKINGS}/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


async def test_missing_and_foreign_bookings_are_indistinguishable(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()

    foreign = await as_omar.get(f"{BOOKINGS}/{created['id']}")
    missing = await as_omar.get(f"{BOOKINGS}/{uuid.uuid4()}")

    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json())


async def test_malformed_booking_id_is_rejected(as_layla: AsyncClient) -> None:
    assert (await as_layla.get(f"{BOOKINGS}/not-a-uuid")).status_code == 422


async def test_viewing_a_booking_requires_authentication(
    as_layla: AsyncClient, client: AsyncClient
) -> None:
    created = (await as_layla.post(BOOKINGS, json=payload())).json()

    assert (await client.get(f"{BOOKINGS}/{created['id']}")).status_code == 401


# --- My bookings ------------------------------------------------------------------


async def test_my_bookings_requires_authentication(client: AsyncClient) -> None:
    assert (await client.get(MINE)).status_code == 401


async def test_my_bookings_is_empty_for_a_new_employee(as_layla: AsyncClient) -> None:
    assert (await as_layla.get(MINE)).json() == []
    assert (await as_layla.get(MINE, params={"scope": "past"})).json() == []


async def test_my_bookings_returns_only_the_employees_own_bookings(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    await as_layla.post(BOOKINGS, json=payload(10, 11, title="Layla's meeting"))
    await as_omar.post(BOOKINGS, json=payload(11, 12, title="Omar's meeting"))

    laylas = (await as_layla.get(MINE)).json()
    omars = (await as_omar.get(MINE)).json()

    assert [b["title"] for b in laylas] == ["Layla's meeting"]
    assert [b["title"] for b in omars] == ["Omar's meeting"]


async def test_upcoming_is_the_default_scope_and_is_sorted_soonest_first(
    as_layla: AsyncClient,
) -> None:
    await as_layla.post(BOOKINGS, json=payload(14, 15, title="Later"))
    await as_layla.post(BOOKINGS, json=payload(9, 10, title="Sooner"))

    default = (await as_layla.get(MINE)).json()
    explicit = (await as_layla.get(MINE, params={"scope": "upcoming"})).json()

    assert [b["title"] for b in default] == ["Sooner", "Later"]
    assert default == explicit


async def test_scopes_split_bookings_into_upcoming_and_past(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory
) -> None:
    now = datetime.now(KUWAIT)
    await make_booking(layla, at(10, day=-9), at(11, day=-9), title="Older")
    await make_booking(layla, at(10, day=-8), at(11, day=-8), title="Recent")
    await make_booking(
        layla, now - timedelta(minutes=10), now + timedelta(minutes=20), title="Running"
    )
    await as_layla.post(BOOKINGS, json=payload(title="Future"))
    cancelled = (await as_layla.post(BOOKINGS, json=payload(13, 14, title="Called off"))).json()
    await as_layla.delete(f"{BOOKINGS}/{cancelled['id']}")

    upcoming = (await as_layla.get(MINE, params={"scope": "upcoming"})).json()
    past = (await as_layla.get(MINE, params={"scope": "past"})).json()

    # Upcoming: confirmed and not finished, soonest first. A cancelled booking is not upcoming.
    assert [b["title"] for b in upcoming] == ["Running", "Future"]
    # Past: finished or cancelled, most recent first, each showing its status.
    assert [(b["title"], b["status"]) for b in past] == [
        ("Called off", "cancelled"),
        ("Recent", "confirmed"),
        ("Older", "confirmed"),
    ]


async def test_unknown_scope_is_rejected(as_layla: AsyncClient) -> None:
    assert (await as_layla.get(MINE, params={"scope": "everything"})).status_code == 422


async def test_limit_caps_the_number_of_results(as_layla: AsyncClient) -> None:
    for hour in (9, 10, 11):
        await as_layla.post(BOOKINGS, json=payload(hour, hour + 1))

    assert len((await as_layla.get(MINE, params={"limit": 2})).json()) == 2
    assert (await as_layla.get(MINE, params={"limit": 0})).status_code == 422


async def test_deactivated_employee_loses_access_to_bookings(
    as_layla: AsyncClient, layla: Employee, db: AsyncSession
) -> None:
    await as_layla.post(BOOKINGS, json=payload())
    layla.is_active = False
    await db.commit()

    assert (await as_layla.get(MINE)).status_code == 401
    assert (await as_layla.post(BOOKINGS, json=payload(12, 13))).status_code == 401
