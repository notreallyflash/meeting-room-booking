"""Bookings in several rooms (V2 Slice 1B): isolation, locking, room and capacity rules.

Everything here runs against the real PostgreSQL test database: the advisory locks,
the FOR SHARE room lock and the room-scoped exclusion constraint cannot be mocked.
Rooms made by make_room are removed after each test by the engine fixture.

Each HTTP request gets its own database session from the test engine's pool
(make_client), so parallel requests really are parallel transactions. Every wait on
the database is bounded by REQUEST_TIMEOUT, so a lock that is never released fails
the test instead of hanging the run.
"""

import asyncio
import contextlib
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.bookings import service
from app.models import Booking, Employee
from app.rooms import HQ_ROOM_ID
from tests.conftest import (
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
    RoomFactory,
    at,
    iso,
)

REQUEST_TIMEOUT = 30  # seconds; far above normal, and only reached if a lock is stuck
BOOKINGS = "/api/v1/bookings"
MINE = "/api/v1/bookings/mine"
CONFLICT = {"detail": "The room is already booked for some or all of that time."}
ROOM_NOT_FOUND = {"detail": "Room not found."}
ROOM_INACTIVE = {"detail": "This room is not available for booking."}
# Room A's booking request, waiting (not granted) for the room's two-part advisory lock
# in this database. pg_locks shows the two int4 halves as unsigned oids, in classid and
# objid, with objsubid 2 marking the two-part form.
WAITING_FOR_ROOM_LOCK = text(
    "SELECT count(*) FROM pg_locks"
    " WHERE locktype = 'advisory' AND NOT granted AND objsubid = 2"
    " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
    " AND classid::bigint = :class_id AND objid::bigint = :obj_id"
)
CAPACITY_UNKNOWN = {
    "detail": "This room's capacity is not set yet, so an attendee count cannot be checked. "
    "Leave it out."
}


def payload(
    start_hour: float = 10, end_hour: float = 11, room: object = None, **extra: object
) -> dict[str, object]:
    def when(hour: float) -> str:
        return iso(at(int(hour), int(hour % 1 * 60)))

    body: dict[str, object] = {"title": "Team sync", "start_at": when(start_hour)}
    body["end_at"] = when(end_hour)
    if room is not None:
        body["room_id"] = str(room)
    return body | extra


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


# --- Room isolation -----------------------------------------------------------------


async def test_an_overlap_in_the_same_room_is_refused(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room()
    assert (await as_layla.post(BOOKINGS, json=payload(10, 12, room.id))).status_code == 201

    response = await as_omar.post(BOOKINGS, json=payload(11, 13, room.id))

    assert response.status_code == 409
    assert response.json() == CONFLICT
    assert await count_bookings(db) == 1


async def test_the_same_time_in_different_rooms_is_allowed(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory
) -> None:
    first, second = await make_room(), await make_room()

    responses = [
        await as_layla.post(BOOKINGS, json=payload(10, 12)),  # HQ
        await as_omar.post(BOOKINGS, json=payload(10, 12, first.id)),
        await as_omar.post(BOOKINGS, json=payload(11, 13, second.id)),
    ]

    assert [r.status_code for r in responses] == [201, 201, 201]
    assert [r.json()["room_id"] for r in responses] == [
        str(HQ_ROOM_ID),
        str(first.id),
        str(second.id),
    ]


async def test_adjacent_bookings_in_one_room_are_allowed(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    room = await make_room()
    assert (await as_layla.post(BOOKINGS, json=payload(10, 11, room.id))).status_code == 201
    assert (await as_layla.post(BOOKINGS, json=payload(11, 12, room.id))).status_code == 201


async def test_a_cancelled_booking_frees_its_slot_in_that_room(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory
) -> None:
    room = await make_room()
    created = (await as_layla.post(BOOKINGS, json=payload(10, 11, room.id))).json()
    await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert (await as_omar.post(BOOKINGS, json=payload(10, 11, room.id))).status_code == 201


async def test_a_booking_in_another_room_does_not_block_the_hq_room(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory
) -> None:
    room = await make_room()
    assert (await as_omar.post(BOOKINGS, json=payload(10, 11, room.id))).status_code == 201

    v1_request = await as_layla.post(BOOKINGS, json=payload(10, 11))  # no room_id: HQ

    assert v1_request.status_code == 201
    assert v1_request.json()["room_id"] == str(HQ_ROOM_ID)


@pytest.mark.parametrize("room", [None, "null", "hq"])
async def test_no_room_null_room_and_the_hq_id_all_book_the_hq_room(
    as_layla: AsyncClient, room: str | None
) -> None:
    body = payload()
    if room == "null":
        body["room_id"] = None
    elif room == "hq":
        body["room_id"] = str(HQ_ROOM_ID)

    response = await as_layla.post(BOOKINGS, json=body)

    assert response.status_code == 201
    assert (response.json()["room_id"], response.json()["attendee_count"]) == (
        str(HQ_ROOM_ID),
        None,
    )


async def test_an_employee_may_hold_overlapping_bookings_in_different_rooms(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    """Owner decision #5: allowed. A UI warning may come in Slice 3, not a refusal."""
    room = await make_room()

    in_hq = await as_layla.post(BOOKINGS, json=payload(10, 12))
    elsewhere = await as_layla.post(BOOKINGS, json=payload(11, 13, room.id))

    assert (in_hq.status_code, elsewhere.status_code) == (201, 201)
    assert len((await as_layla.get(MINE)).json()) == 2


# --- Concurrency ----------------------------------------------------------------------


async def test_concurrent_requests_for_one_room_create_exactly_one_booking(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room()
    requests = [
        client.post(BOOKINGS, json=payload(10, 11, room.id))
        for client in (as_layla, as_omar)
        for _ in range(6)
    ]

    async with asyncio.timeout(REQUEST_TIMEOUT):
        responses = await asyncio.gather(*requests)

    assert sorted(r.status_code for r in responses) == [201] + [409] * 11
    assert await count_bookings(db) == 1


async def test_concurrent_overlaps_in_one_room_are_stopped_by_the_constraint_alone(
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    make_room: RoomFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the pre-check reporting 'free' every time, only the exclusion constraint
    stands between the requests: every loser still gets the normal 409."""

    async def always_free(*args: object, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(service, "has_conflict", always_free)
    room = await make_room()
    # Every window contains 11:00-11:30, so every pair overlaps: exactly one can win,
    # whatever order the requests take the room's lock in.
    windows = [(10, 12), (11, 13), (10.5, 11.5), (11, 12), (9, 11.5), (11, 11.5)]
    requests = [
        client.post(BOOKINGS, json=payload(start, end, room.id))
        for client in (as_layla, as_omar)
        for start, end in windows
    ]

    async with asyncio.timeout(REQUEST_TIMEOUT):
        responses = await asyncio.gather(*requests)

    assert len(requests) == 12  # 2 employees x 6 windows
    assert sorted(r.status_code for r in responses) == [201] + [409] * 11
    assert all(r.json() == CONFLICT for r in responses if r.status_code == 409)
    stored = await db.scalar(
        select(func.count()).select_from(Booking).where(Booking.room_id == room.id)
    )
    assert stored == 1


async def test_concurrent_requests_for_several_rooms_succeed_once_per_room(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    rooms = [HQ_ROOM_ID] + [(await make_room()).id for _ in range(2)]
    requests = [
        client.post(BOOKINGS, json=payload(10, 11, room))
        for room in rooms
        for client in (as_layla, as_omar)
        for _ in range(2)
    ]

    async with asyncio.timeout(REQUEST_TIMEOUT):
        responses = await asyncio.gather(*requests)

    assert len(requests) == 12  # 3 rooms x 2 employees x 2 requests
    assert sorted(r.status_code for r in responses) == [201] * 3 + [409] * 9
    created = [r.json()["room_id"] for r in responses if r.status_code == 201]
    assert sorted(created) == sorted(str(room) for room in rooms)  # one winner per room
    assert await count_bookings(db) == 3


async def test_the_advisory_lock_holds_up_one_room_only(
    engine: AsyncEngine, as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    """While another transaction holds room A's lock, room B books at once and room A
    waits; when the lock is released, room A's booking goes through."""
    room_a, room_b = await make_room(), await make_room()
    assert service.room_lock_key(room_a.id) != service.room_lock_key(room_b.id)

    in_a: asyncio.Task | None = None
    try:
        async with engine.connect() as holder:  # its own connection, outside the app's sessions
            try:
                await holder.execute(
                    text("SELECT pg_advisory_xact_lock(:class, :key)"),
                    {"class": service.BOOKING_LOCK_CLASS, "key": service.room_lock_key(room_a.id)},
                )

                in_b = await asyncio.wait_for(
                    as_layla.post(BOOKINGS, json=payload(10, 11, room_b.id)), REQUEST_TIMEOUT
                )
                assert in_b.status_code == 201  # not held up by room A's lock

                in_a = asyncio.create_task(as_layla.post(BOOKINGS, json=payload(10, 11, room_a.id)))
                room_a_lock = {
                    "class_id": service.BOOKING_LOCK_CLASS,
                    "obj_id": service.room_lock_key(room_a.id) % 2**32,  # as the unsigned oid
                }
                async with asyncio.timeout(REQUEST_TIMEOUT):  # until it waits on room A's lock
                    while not await holder.scalar(WAITING_FOR_ROOM_LOCK, room_a_lock):
                        if in_a.done():
                            pytest.fail("room A's request finished while its lock was held")
                        await asyncio.sleep(0.05)
                assert not in_a.done()
            finally:
                await holder.rollback()  # always ends the transaction, releasing room A's lock

        assert in_a is not None
        in_a_response = await asyncio.wait_for(in_a, REQUEST_TIMEOUT)  # never left pending
        assert in_a_response.status_code == 201
    finally:
        if in_a is not None and not in_a.done():  # a failure above: still settle it
            with contextlib.suppress(Exception):
                await asyncio.wait_for(in_a, REQUEST_TIMEOUT)


def test_the_room_lock_key_is_a_stable_signed_32_bit_integer() -> None:
    keys = {service.room_lock_key(uuid.uuid4()) for _ in range(200)}
    assert all(-(2**31) <= key < 2**31 for key in keys)
    assert service.room_lock_key(HQ_ROOM_ID) == service.room_lock_key(uuid.UUID(str(HQ_ROOM_ID)))
    assert len(keys) > 190  # spread out; a rare collision only makes two rooms take turns


# --- Room validation ----------------------------------------------------------------


async def test_an_unknown_room_is_refused(as_layla: AsyncClient, db: AsyncSession) -> None:
    response = await as_layla.post(BOOKINGS, json=payload(room=uuid.uuid4()))

    assert response.status_code == 422
    assert response.json() == ROOM_NOT_FOUND
    assert await count_bookings(db) == 0


@pytest.mark.parametrize("room_id", ["not-a-uuid", 7, ""])
async def test_a_malformed_room_id_is_refused(
    as_layla: AsyncClient, db: AsyncSession, room_id: object
) -> None:
    response = await as_layla.post(BOOKINGS, json=payload(room_id=room_id))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "room_id"]
    assert await count_bookings(db) == 0


async def test_an_inactive_room_is_refused(
    as_layla: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room(is_active=False)

    response = await as_layla.post(BOOKINGS, json=payload(room=room.id))

    assert response.status_code == 409
    assert response.json() == ROOM_INACTIVE
    assert await count_bookings(db) == 0


async def test_an_inactive_room_is_reported_before_an_overlap(
    as_layla: AsyncClient,
    layla: Employee,
    make_room: RoomFactory,
    make_booking: BookingFactory,
) -> None:
    room = await make_room(is_active=False)
    await make_booking(layla, at(10), at(11), room_id=room.id)  # from before deactivation

    response = await as_layla.post(BOOKINGS, json=payload(10, 11, room.id))

    assert response.status_code == 409
    assert response.json() == ROOM_INACTIVE


async def test_an_active_room_returns_its_stored_room_and_count_everywhere(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    room = await make_room(capacity=8)
    created = (await as_layla.post(BOOKINGS, json=payload(room=room.id, attendee_count=5))).json()
    expected = {"room_id": str(room.id), "attendee_count": 5}

    listed = (await as_layla.get(MINE)).json()
    details = (await as_layla.get(f"{BOOKINGS}/{created['id']}")).json()
    cancelled = (await as_layla.delete(f"{BOOKINGS}/{created['id']}")).json()

    for body in (created, listed[0], details, cancelled):
        assert {key: body[key] for key in expected} == expected


async def test_responses_come_from_the_stored_booking(
    as_layla: AsyncClient,
    layla: Employee,
    make_room: RoomFactory,
    make_booking: BookingFactory,
) -> None:
    """A booking written straight to the database is returned with its stored values."""
    room = await make_room(capacity=10)
    stored = await make_booking(layla, at(10), at(11), room_id=room.id, attendee_count=7)

    details = (await as_layla.get(f"{BOOKINGS}/{stored.id}")).json()

    assert (details["room_id"], details["attendee_count"]) == (str(room.id), 7)


# --- Attendee count and capacity ------------------------------------------------------


@pytest.mark.parametrize("count", [None, 1, 5, 6])
async def test_a_count_up_to_the_capacity_is_accepted(
    as_layla: AsyncClient, make_room: RoomFactory, count: int | None
) -> None:
    room = await make_room(capacity=6)
    extra = {} if count is None else {"attendee_count": count}

    response = await as_layla.post(BOOKINGS, json=payload(room=room.id, **extra))

    assert response.status_code == 201
    assert response.json()["attendee_count"] == count


async def test_a_count_above_the_capacity_is_refused(
    as_layla: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room(capacity=6)

    response = await as_layla.post(BOOKINGS, json=payload(room=room.id, attendee_count=7))

    assert response.status_code == 422
    assert response.json() == {"detail": "This room holds at most 6 people."}
    assert await count_bookings(db) == 0


async def test_500_attendees_fit_a_500_seat_room(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    room = await make_room(capacity=500)

    response = await as_layla.post(BOOKINGS, json=payload(room=room.id, attendee_count=500))

    assert response.status_code == 201


@pytest.mark.parametrize("count", [501, 0, -1, "8", 8.0, True])
async def test_an_invalid_count_is_refused_before_any_room_check(
    as_layla: AsyncClient, make_room: RoomFactory, db: AsyncSession, count: object
) -> None:
    room = await make_room(capacity=500)

    response = await as_layla.post(BOOKINGS, json=payload(room=room.id, attendee_count=count))

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "attendee_count"]
    assert await count_bookings(db) == 0


@pytest.mark.parametrize("count", [1, 6])
async def test_any_count_is_refused_while_the_hq_capacity_is_unknown(
    as_layla: AsyncClient, db: AsyncSession, count: int
) -> None:
    response = await as_layla.post(BOOKINGS, json=payload(attendee_count=count))

    assert response.status_code == 422
    assert response.json() == CAPACITY_UNKNOWN
    assert await count_bookings(db) == 0


async def test_no_count_is_fine_while_the_hq_capacity_is_unknown(as_layla: AsyncClient) -> None:
    response = await as_layla.post(BOOKINGS, json=payload())

    assert response.status_code == 201
    assert response.json()["attendee_count"] is None


# --- Error classification -------------------------------------------------------------


class FakeDriverError(Exception):
    def __init__(self, constraint_name: str | None) -> None:
        super().__init__("driver error")
        self.constraint_name = constraint_name


class FakeDbapiError(Exception):
    def __init__(self, sqlstate: str, constraint_name: str | None) -> None:
        super().__init__(f"error mentioning ex_bookings_room_no_overlap ({sqlstate})")
        self.sqlstate = sqlstate
        self.__cause__ = FakeDriverError(constraint_name)


@pytest.mark.parametrize(
    ("sqlstate", "constraint", "is_overlap"),
    [
        ("23P01", "ex_bookings_room_no_overlap", True),
        ("23P01", None, True),  # no name reported: bookings has no other exclusion constraint
        ("23P01", "ex_some_other_constraint", False),
        ("23505", "ex_bookings_room_no_overlap", False),  # unique violation
        ("23503", "fk_bookings_room_id_rooms", False),  # foreign key violation
        ("23514", "ck_bookings_attendee_count_valid", False),  # check violation
    ],
)
def test_only_an_exclusion_violation_of_the_overlap_constraint_is_a_conflict(
    sqlstate: str, constraint: str | None, is_overlap: bool
) -> None:
    error = IntegrityError("INSERT ...", {}, FakeDbapiError(sqlstate, constraint))
    assert service._is_overlap_violation(error) is is_overlap


async def test_the_database_reports_the_new_constraint_by_name(
    layla: Employee, make_room: RoomFactory, make_booking: BookingFactory, db: AsyncSession
) -> None:
    """The real driver error carries SQLSTATE 23P01 and the constraint's name."""
    room = await make_room()
    await make_booking(layla, at(10), at(12), room_id=room.id)

    with pytest.raises(IntegrityError) as raised:
        await make_booking(layla, at(11), at(13), room_id=room.id)
    await db.rollback()

    assert raised.value.orig.sqlstate == "23P01"
    assert raised.value.orig.__cause__.constraint_name == "ex_bookings_room_no_overlap"
    assert service._is_overlap_violation(raised.value)


async def test_an_unrelated_integrity_error_is_not_reported_as_a_conflict(
    layla: Employee, make_room: RoomFactory, db: AsyncSession
) -> None:
    """A CHECK violation (here, a count of 0 that bypassed the API's validation) is
    re-raised as it is, never turned into 'already booked'."""
    room = await make_room(capacity=6)

    with pytest.raises(IntegrityError) as raised:
        await service.create_booking(
            db,
            layla.id,
            title="Bypassed validation",
            description=None,
            start_at=at(10),
            end_at=at(11),
            room_id=room.id,
            attendee_count=0,
        )

    assert raised.value.orig.sqlstate == "23514"
    assert "ck_bookings_attendee_count_valid" in str(raised.value.orig)
    assert await count_bookings(db) == 0
