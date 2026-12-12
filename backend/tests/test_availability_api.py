"""The availability endpoint: one day's schedule."""

import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.models import Employee
from app.rooms import HQ_ROOM_ID, HQ_ROOM_NAME
from tests.conftest import (
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
    RoomFactory,
    SettingsSetter,
    at,
    base_day,
    iso,
)

AVAILABILITY = "/api/v1/availability"
BOOKINGS = "/api/v1/bookings"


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


async def day_schedule(client: AsyncClient, day: int = 0) -> dict:
    target = base_day() + timedelta(days=day)
    response = await client.get(AVAILABILITY, params={"date": target.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


def shape(schedule: dict) -> list[tuple[str, str, str]]:
    """Intervals as (start HH:MM, end HH:MM, status), read from the +03:00 timestamps."""
    return [(i["start_at"][11:16], i["end_at"][11:16], i["status"]) for i in schedule["intervals"]]


async def test_availability_requires_authentication(client: AsyncClient) -> None:
    response = await client.get(AVAILABILITY, params={"date": base_day().isoformat()})

    assert response.status_code == 401


async def test_empty_day_is_entirely_free(as_layla: AsyncClient) -> None:
    schedule = await day_schedule(as_layla)

    assert schedule["date"] == base_day().isoformat()
    assert schedule["timezone"] == "Asia/Kuwait"
    assert schedule["room_name"] == "Test Room"
    assert schedule["slot_minutes"] == 30
    assert schedule["is_working_day"] is True
    assert schedule["bookings"] == []
    # No office hours configured: the window is the whole Kuwait calendar day.
    assert schedule["window"] == {"start_at": iso(at(0)), "end_at": iso(at(0, day=1))}
    assert shape(schedule) == [("00:00", "00:00", "free")]


async def test_day_shows_booked_and_free_intervals_within_office_hours(
    as_layla: AsyncClient, as_omar: AsyncClient, use_settings: SettingsSetter
) -> None:
    use_settings(office_open="08:00", office_close="17:00")
    first = await as_layla.post(
        BOOKINGS, json={"title": "Stand-up", "start_at": iso(at(9)), "end_at": iso(at(9, 30))}
    )
    second = await as_omar.post(
        BOOKINGS, json={"title": "Review", "start_at": iso(at(13)), "end_at": iso(at(15))}
    )

    schedule = await day_schedule(as_layla)

    assert schedule["window"] == {"start_at": iso(at(8)), "end_at": iso(at(17))}
    assert shape(schedule) == [
        ("08:00", "09:00", "free"),
        ("09:00", "09:30", "booked"),
        ("09:30", "13:00", "free"),
        ("13:00", "15:00", "booked"),
        ("15:00", "17:00", "free"),
    ]
    booked_ids = [i["booking_id"] for i in schedule["intervals"] if i["status"] == "booked"]
    assert booked_ids == [first.json()["id"], second.json()["id"]]
    assert all(i["booking_id"] is None for i in schedule["intervals"] if i["status"] == "free")


async def test_bookings_show_title_time_and_booker_name_only(
    as_layla: AsyncClient, as_omar: AsyncClient
) -> None:
    created = await as_omar.post(
        BOOKINGS,
        json={
            "title": "Budget review",
            "description": "Sensitive salary figures",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
        },
    )

    response = await as_layla.get(AVAILABILITY, params={"date": base_day().isoformat()})

    assert response.json()["bookings"] == [
        {
            "id": created.json()["id"],
            "title": "Budget review",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "booked_by": "Omar Test",
            "is_mine": False,
        }
    ]
    # No email, no description, no employee identifier.
    assert "omar@example.com" not in response.text
    assert "Sensitive" not in response.text
    assert "employee_id" not in response.text


async def test_own_bookings_are_flagged(as_layla: AsyncClient, as_omar: AsyncClient) -> None:
    await as_layla.post(
        BOOKINGS, json={"title": "Mine", "start_at": iso(at(10)), "end_at": iso(at(11))}
    )
    await as_omar.post(
        BOOKINGS, json={"title": "Theirs", "start_at": iso(at(11)), "end_at": iso(at(12))}
    )

    schedule = await day_schedule(as_layla)

    assert [(b["title"], b["is_mine"]) for b in schedule["bookings"]] == [
        ("Mine", True),
        ("Theirs", False),
    ]


async def test_only_the_hq_room_appears_in_the_schedule(
    as_layla: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    make_room: RoomFactory,
) -> None:
    """Another room's bookings, even at the same time, never reach the V1 schedule."""
    other = await make_room()
    await make_booking(layla, at(10), at(11), title="HQ meeting")
    await make_booking(layla, at(10), at(11), title="Other room", room_id=other.id)
    await make_booking(layla, at(14), at(15), title="Other room later", room_id=other.id)

    schedule = await day_schedule(as_layla)

    assert [b["title"] for b in schedule["bookings"]] == ["HQ meeting"]
    assert shape(schedule) == [
        ("00:00", "10:00", "free"),
        ("10:00", "11:00", "booked"),
        ("11:00", "00:00", "free"),
    ]
    assert schedule["room_name"] == "Test Room"  # still ROOM_NAME, not the database name


async def test_cancelled_booking_no_longer_blocks_availability(as_layla: AsyncClient) -> None:
    created = await as_layla.post(
        BOOKINGS, json={"title": "Off", "start_at": iso(at(10)), "end_at": iso(at(11))}
    )
    assert len((await day_schedule(as_layla))["bookings"]) == 1

    await as_layla.delete(f"{BOOKINGS}/{created.json()['id']}")
    schedule = await day_schedule(as_layla)

    assert schedule["bookings"] == []
    assert shape(schedule) == [("00:00", "00:00", "free")]


async def test_only_the_requested_day_is_returned(as_layla: AsyncClient) -> None:
    await as_layla.post(
        BOOKINGS, json={"title": "Today", "start_at": iso(at(10)), "end_at": iso(at(11))}
    )
    await as_layla.post(
        BOOKINGS,
        json={"title": "Tomorrow", "start_at": iso(at(10, day=1)), "end_at": iso(at(11, day=1))},
    )

    assert [b["title"] for b in (await day_schedule(as_layla))["bookings"]] == ["Today"]
    assert [b["title"] for b in (await day_schedule(as_layla, day=1))["bookings"]] == ["Tomorrow"]
    assert (await day_schedule(as_layla, day=2))["bookings"] == []


async def test_day_boundaries_use_kuwait_time_not_utc(as_layla: AsyncClient) -> None:
    # 01:00 Kuwait is 22:00 UTC on the previous date. It must appear on the Kuwait date.
    await as_layla.post(
        BOOKINGS, json={"title": "Early", "start_at": iso(at(1)), "end_at": iso(at(2))}
    )

    assert [b["title"] for b in (await day_schedule(as_layla))["bookings"]] == ["Early"]
    assert (await day_schedule(as_layla, day=-1))["bookings"] == []


async def test_booking_running_past_midnight_appears_on_both_days(as_layla: AsyncClient) -> None:
    created = await as_layla.post(
        BOOKINGS,
        json={"title": "Overnight", "start_at": iso(at(22)), "end_at": iso(at(2, day=1))},
    )
    assert created.status_code == 201  # allowed because no office hours are configured

    first_day = await day_schedule(as_layla)
    second_day = await day_schedule(as_layla, day=1)

    assert shape(first_day) == [("00:00", "22:00", "free"), ("22:00", "00:00", "booked")]
    assert shape(second_day) == [("00:00", "02:00", "booked"), ("02:00", "00:00", "free")]
    # The booking itself keeps its true start and end on both days.
    for schedule in (first_day, second_day):
        assert schedule["bookings"][0]["start_at"] == iso(at(22))
        assert schedule["bookings"][0]["end_at"] == iso(at(2, day=1))


async def test_non_working_day_has_no_window_or_intervals(
    as_layla: AsyncClient, use_settings: SettingsSetter
) -> None:
    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[base_day().weekday()]
    other_day = "mon" if weekday != "mon" else "tue"
    use_settings(working_days=other_day)

    schedule = await day_schedule(as_layla)

    assert schedule["is_working_day"] is False
    assert schedule["window"] is None
    assert schedule["intervals"] == []


async def test_existing_booking_outside_office_hours_is_listed_but_not_in_intervals(
    as_layla: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    use_settings: SettingsSetter,
) -> None:
    """For example, a booking made before office hours were configured."""
    await make_booking(layla, at(6), at(7), title="Before the rule")
    use_settings(office_open="08:00", office_close="17:00")

    schedule = await day_schedule(as_layla)

    assert [b["title"] for b in schedule["bookings"]] == ["Before the rule"]
    assert shape(schedule) == [("08:00", "17:00", "free")]


async def test_past_dates_can_be_viewed(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory
) -> None:
    await make_booking(layla, at(10, day=-8), at(11, day=-8), title="Last week")

    schedule = await day_schedule(as_layla, day=-8)

    assert [b["title"] for b in schedule["bookings"]] == ["Last week"]


@pytest.mark.parametrize("value", ["", "tomorrow", "2026-13-01", "01/12/2026"])
async def test_invalid_date_is_rejected(as_layla: AsyncClient, value: str) -> None:
    assert (await as_layla.get(AVAILABILITY, params={"date": value})).status_code == 422


async def test_missing_date_is_rejected(as_layla: AsyncClient) -> None:
    assert (await as_layla.get(AVAILABILITY)).status_code == 422


@pytest.mark.parametrize("value", ["0001-01-01", "1999-12-31", "2101-01-01", "9999-12-31"])
async def test_dates_outside_the_supported_range_are_rejected(
    as_layla: AsyncClient, value: str
) -> None:
    response = await as_layla.get(AVAILABILITY, params={"date": value})

    assert response.status_code == 422
    assert "between 2000-01-01 and 2100-12-31" in response.json()["detail"]


# One room's schedule: ?room_id= (the V2 bridge until GET /calendar). Every test above
# runs without room_id, and so checks that the V1 response is unchanged.

ROOM_NOT_FOUND = {"detail": "Room not found."}


async def room_schedule(client: AsyncClient, room_id: object, day: int = 0) -> dict:
    target = base_day() + timedelta(days=day)
    response = await client.get(
        AVAILABILITY, params={"date": target.isoformat(), "room_id": str(room_id)}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_room_shows_only_its_own_confirmed_bookings(
    as_layla: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    make_room: RoomFactory,
) -> None:
    board = await make_room(name="Board Room", capacity=12)
    await make_booking(layla, at(10), at(11), title="HQ meeting")
    await make_booking(layla, at(10), at(11), title="Board meeting", room_id=board.id)
    await make_booking(layla, at(14), at(15), title="Board later", room_id=board.id)
    await make_booking(
        layla, at(16), at(17), title="Board cancelled", room_id=board.id, status="cancelled"
    )

    schedule = await room_schedule(as_layla, board.id)

    assert schedule["room_name"] == "Board Room"  # the stored name, as GET /rooms shows it
    assert [b["title"] for b in schedule["bookings"]] == ["Board meeting", "Board later"]
    assert shape(schedule) == [
        ("00:00", "10:00", "free"),
        ("10:00", "11:00", "booked"),
        ("11:00", "14:00", "free"),
        ("14:00", "15:00", "booked"),
        ("15:00", "00:00", "free"),
    ]


async def test_the_same_time_booked_in_two_rooms_shows_in_each_room_only(
    as_layla: AsyncClient, as_omar: AsyncClient, make_room: RoomFactory
) -> None:
    board = await make_room(name="Board Room", capacity=12)
    focus = await make_room(name="Focus Room", capacity=4)
    in_board = await as_omar.post(
        BOOKINGS,
        json={
            "title": "Budget review",
            "description": "Sensitive salary figures",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "room_id": str(board.id),
        },
    )
    in_focus = await as_layla.post(
        BOOKINGS,
        json={
            "title": "One to one",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "room_id": str(focus.id),
        },
    )
    assert in_board.status_code == in_focus.status_code == 201

    board_day = await room_schedule(as_layla, board.id)
    focus_day = await room_schedule(as_layla, focus.id)

    # The same fields as the V1 schedule: no email, description or employee id.
    assert board_day["bookings"] == [
        {
            "id": in_board.json()["id"],
            "title": "Budget review",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "booked_by": "Omar Test",
            "is_mine": False,
        }
    ]
    assert focus_day["bookings"] == [
        {
            "id": in_focus.json()["id"],
            "title": "One to one",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "booked_by": "Layla Test",
            "is_mine": True,
        }
    ]
    booked_ten_to_eleven = [
        ("00:00", "10:00", "free"),
        ("10:00", "11:00", "booked"),
        ("11:00", "00:00", "free"),
    ]
    assert shape(board_day) == shape(focus_day) == booked_ten_to_eleven
    assert (await day_schedule(as_layla))["bookings"] == []  # the HQ room is still free


async def test_the_hq_room_id_gives_the_default_schedule_under_the_stored_name(
    as_layla: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    make_room: RoomFactory,
) -> None:
    elsewhere = await make_room()
    await make_booking(layla, at(10), at(11), title="HQ meeting")
    await make_booking(layla, at(12), at(13), title="Elsewhere", room_id=elsewhere.id)

    default = await day_schedule(as_layla)
    explicit = await room_schedule(as_layla, HQ_ROOM_ID)

    assert default["room_name"] == "Test Room"  # ROOM_NAME, unchanged without room_id
    assert explicit["room_name"] == HQ_ROOM_NAME
    assert {**explicit, "room_name": None} == {**default, "room_name": None}


@pytest.mark.parametrize("room", ["unknown", "inactive"])
async def test_an_unknown_or_inactive_room_is_not_found(
    as_layla: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    make_room: RoomFactory,
    room: str,
) -> None:
    if room == "unknown":
        room_id = uuid.uuid4()
    else:
        inactive = await make_room(is_active=False)
        await make_booking(layla, at(10), at(11), title="Before it closed", room_id=inactive.id)
        room_id = inactive.id

    response = await as_layla.get(
        AVAILABILITY, params={"date": base_day().isoformat(), "room_id": str(room_id)}
    )

    assert response.status_code == 404
    assert response.json() == ROOM_NOT_FOUND


@pytest.mark.parametrize("value", ["not-a-uuid", "7", ""])
async def test_a_malformed_room_id_is_rejected(as_layla: AsyncClient, value: str) -> None:
    response = await as_layla.get(
        AVAILABILITY, params={"date": base_day().isoformat(), "room_id": value}
    )

    assert response.status_code == 422


async def test_a_room_schedule_requires_authentication(
    client: AsyncClient, make_room: RoomFactory
) -> None:
    """401 whether or not the room exists, so signed-out callers learn nothing about rooms."""
    room = await make_room()

    for room_id in (room.id, uuid.uuid4()):
        response = await client.get(
            AVAILABILITY, params={"date": base_day().isoformat(), "room_id": str(room_id)}
        )
        assert response.status_code == 401
