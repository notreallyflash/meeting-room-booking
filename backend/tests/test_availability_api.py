"""The availability endpoint: one day's schedule."""

from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.models import Employee
from tests.conftest import (
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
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
