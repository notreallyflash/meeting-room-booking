"""GET /api/v1/rooms: the read-only list of active rooms (V2 Slice 1).

Runs against the real PostgreSQL test database, where migration 0006 has seeded the HQ
room. Rooms made by make_room, and any change to the HQ room, are undone after each
test by the engine fixture (reset_rooms).
"""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Employee, Room
from app.rooms import HQ_ROOM_ID, HQ_ROOM_NAME
from tests.conftest import ClientFactory, EmployeeFactory, RoomFactory, at, iso

ROOMS = "/api/v1/rooms"
BOOKINGS = "/api/v1/bookings"
ROOM_FIELDS = {"id", "name", "capacity", "description", "amenities", "is_active"}
HQ_ROOM = {
    "id": str(HQ_ROOM_ID),
    "name": HQ_ROOM_NAME,
    "capacity": None,
    "description": None,
    "amenities": [],
    "is_active": True,
}


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee()


@pytest.fixture
async def as_layla(make_client: ClientFactory, layla: Employee) -> AsyncClient:
    return await make_client(logged_in_as=layla.email)


async def list_rooms(client: AsyncClient) -> list[dict]:
    response = await client.get(ROOMS)
    assert response.status_code == 200, response.text
    return response.json()


async def deactivate_hq_room(db: AsyncSession) -> None:
    await db.execute(update(Room).where(Room.id == HQ_ROOM_ID).values(is_active=False))
    await db.commit()


async def count_rooms(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Room))


# --- Access ---------------------------------------------------------------------------


async def test_rooms_require_authentication(client: AsyncClient) -> None:
    assert (await client.get(ROOMS)).status_code == 401


async def test_a_deactivated_employee_loses_access_to_rooms(
    as_layla: AsyncClient, layla: Employee, db: AsyncSession
) -> None:
    assert (await as_layla.get(ROOMS)).status_code == 200
    layla.is_active = False
    await db.commit()

    assert (await as_layla.get(ROOMS)).status_code == 401


# --- Contents -------------------------------------------------------------------------


async def test_a_fresh_database_lists_only_the_seeded_hq_room(as_layla: AsyncClient) -> None:
    rooms = await list_rooms(as_layla)

    assert rooms == [HQ_ROOM]
    assert set(rooms[0]) == ROOM_FIELDS


async def test_additional_rooms_are_listed_with_their_stored_values(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    board = await make_room(
        name="Board Room",
        capacity=12,
        description="Second floor, by the lifts",
        amenities=["display", "video_conferencing", "whiteboard"],
    )
    huddle = await make_room(name="Huddle", capacity=4)

    rooms = await list_rooms(as_layla)

    assert rooms == [
        {
            "id": str(board.id),
            "name": "Board Room",
            "capacity": 12,
            "description": "Second floor, by the lifts",
            "amenities": ["display", "video_conferencing", "whiteboard"],
            "is_active": True,
        },
        HQ_ROOM,
        {
            "id": str(huddle.id),
            "name": "Huddle",
            "capacity": 4,
            "description": None,
            "amenities": [],
            "is_active": True,
        },
    ]
    assert all(set(room) == ROOM_FIELDS for room in rooms)


async def test_rooms_are_ordered_by_name_ignoring_case(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    for name in ("beta", "Alpha", "charlie"):
        await make_room(name=name)

    rooms = await list_rooms(as_layla)

    assert [room["name"] for room in rooms] == ["Alpha", "beta", "charlie", HQ_ROOM_NAME]


# --- Inactive rooms -------------------------------------------------------------------


async def test_an_inactive_room_is_not_listed(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    await make_room(name="Closed for works", is_active=False)
    open_room = await make_room(name="Open room")

    rooms = await list_rooms(as_layla)

    assert [room["id"] for room in rooms] == [str(HQ_ROOM_ID), str(open_room.id)]
    assert all(room["is_active"] is True for room in rooms)


async def test_an_inactive_hq_room_is_not_listed(
    as_layla: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    other = await make_room(name="Other room")
    await deactivate_hq_room(db)

    rooms = await list_rooms(as_layla)

    assert [room["id"] for room in rooms] == [str(other.id)]


async def test_no_active_room_gives_an_empty_list(
    as_layla: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    await make_room(is_active=False)
    await deactivate_hq_room(db)

    assert await list_rooms(as_layla) == []


# --- Read-only, and usable for booking ------------------------------------------------


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_the_rooms_list_is_read_only(
    as_layla: AsyncClient, db: AsyncSession, method: str
) -> None:
    before = await count_rooms(db)

    response = await as_layla.request(method, ROOMS, json={"name": "New room", "capacity": 4})

    assert response.status_code == 405
    assert await count_rooms(db) == before


async def test_a_listed_room_can_be_booked_by_its_id(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    await make_room(name="Listed room", capacity=6)
    listed = next(room for room in await list_rooms(as_layla) if room["name"] == "Listed room")

    response = await as_layla.post(
        BOOKINGS,
        json={
            "title": "Planning",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "room_id": listed["id"],
            "attendee_count": 4,
        },
    )

    assert response.status_code == 201, response.text
    assert (response.json()["room_id"], response.json()["attendee_count"]) == (listed["id"], 4)
