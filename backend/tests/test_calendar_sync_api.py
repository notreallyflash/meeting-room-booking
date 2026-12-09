"""Bookings and Google Calendar (design G1.5): what the booking API does with sync.

Google is replaced by a recording fake through get_calendar_sync, except in the two
tests at the end, which use the real sync code over a scripted HTTPS layer. They
check the booking side: the booking is saved first and never undone, the state is
reported honestly (and stored, so reads show it), and the right event operation is
asked for. Retries, leases and recovery are in test_calendar_sync_state.py.
"""

import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from httpx import AsyncClient

from app import google_calendar
from app.google_calendar import EventDetails, Outcome, get_calendar_sync
from app.main import app
from app.models import Employee
from tests.conftest import (
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
    RoomFactory,
    SettingsSetter,
    at,
    iso,
)

BOOKINGS = "/api/v1/bookings"


SYNCED = Outcome(ok=True)
TRANSIENT = Outcome(ok=False, reason="deleting the event answered 503 backendError")
PERMANENT = Outcome(ok=False, permanent=True, reason="the event id is taken")


@dataclass
class FakeCalendar:
    """Records what the API asks for and answers with `outcome` (or raises `error`)."""

    enabled = True
    outcome: Outcome = SYNCED
    error: Exception | None = None
    created: list[EventDetails] = field(default_factory=list)
    removed: list[uuid.UUID] = field(default_factory=list)

    async def ensure_event(self, details: EventDetails) -> Outcome:
        self.created.append(details)
        if self.error:
            raise self.error
        return self.outcome

    async def remove_event(self, booking_id: uuid.UUID) -> Outcome:
        self.removed.append(booking_id)
        if self.error:
            raise self.error
        return self.outcome


@pytest.fixture
def calendar() -> Iterator[FakeCalendar]:
    fake = FakeCalendar()
    app.dependency_overrides[get_calendar_sync] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_calendar_sync, None)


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


def booking(room_id: object = None, start: int = 10, end: int = 11) -> dict[str, object]:
    body: dict[str, object] = {
        "title": "Design review",
        "start_at": iso(at(start)),
        "end_at": iso(at(end)),
    }
    if room_id is not None:
        body["room_id"] = str(room_id)
    return body


# How each kind of failure is reported: retried automatically ("pending"), or not
# worth retrying ("failed").
FAILURES = [("transient", "pending"), ("permanent", "failed"), ("raises", "pending")]


def make_failure(calendar: FakeCalendar, failure: str) -> None:
    if failure == "transient":
        calendar.outcome = TRANSIENT
    elif failure == "permanent":
        calendar.outcome = PERMANENT
    else:  # a bug in the sync code itself
        calendar.error = RuntimeError("unexpected")


# --- Creating ---------------------------------------------------------------------------


async def test_a_new_booking_gets_its_event_and_reports_synced(
    as_layla: AsyncClient, calendar: FakeCalendar, make_room: RoomFactory
) -> None:
    room = await make_room(name="Board Room", capacity=12)

    response = await as_layla.post(
        BOOKINGS, json=booking(room.id) | {"description": "Private notes"}
    )

    assert response.status_code == 201
    created = response.json()
    assert created["calendar_sync"] == "synced"
    assert (created["status"], created["room_id"]) == ("confirmed", str(room.id))
    assert calendar.created == [
        EventDetails(
            booking_id=uuid.UUID(created["id"]),
            title="Design review",
            start_at=at(10),
            end_at=at(11),
            room_name="Board Room",
        )
    ]
    assert calendar.removed == []


@pytest.mark.parametrize(("failure", "shown"), FAILURES)
async def test_a_calendar_failure_never_undoes_the_booking(
    as_layla: AsyncClient, calendar: FakeCalendar, failure: str, shown: str
) -> None:
    make_failure(calendar, failure)

    response = await as_layla.post(BOOKINGS, json=booking())

    assert response.status_code == 201
    assert response.json()["calendar_sync"] == shown
    mine = (await as_layla.get(f"{BOOKINGS}/mine")).json()
    assert [(b["id"], b["calendar_sync"]) for b in mine] == [(response.json()["id"], shown)]


async def test_reading_bookings_reports_the_stored_sync_state(
    as_layla: AsyncClient, calendar: FakeCalendar, layla: Employee, make_booking: BookingFactory
) -> None:
    created = (await as_layla.post(BOOKINGS, json=booking())).json()
    calendar.outcome = TRANSIENT
    retrying = (await as_layla.post(BOOKINGS, json=booking(start=12, end=13))).json()
    # Made before sync state was kept (or directly in the database): nothing known.
    legacy = await make_booking(layla, at(14), at(15))

    mine = {b["id"]: b["calendar_sync"] for b in (await as_layla.get(f"{BOOKINGS}/mine")).json()}
    one = (await as_layla.get(f"{BOOKINGS}/{created['id']}")).json()

    assert mine == {created["id"]: "synced", retrying["id"]: "pending", str(legacy.id): None}
    assert one["calendar_sync"] == "synced"


async def test_a_refused_booking_never_reaches_the_calendar(
    as_layla: AsyncClient, as_omar: AsyncClient, calendar: FakeCalendar
) -> None:
    assert (await as_layla.post(BOOKINGS, json=booking())).status_code == 201
    calendar.created.clear()

    assert (await as_omar.post(BOOKINGS, json=booking())).status_code == 409  # taken
    assert (await as_omar.post(BOOKINGS, json=booking(start=12, end=11))).status_code == 422
    assert (await as_omar.post(BOOKINGS, json=booking(uuid.uuid4()))).status_code == 422

    assert calendar.created == []
    assert calendar.removed == []


# --- Cancelling -------------------------------------------------------------------------


async def test_cancelling_deletes_the_event(as_layla: AsyncClient, calendar: FakeCalendar) -> None:
    created = (await as_layla.post(BOOKINGS, json=booking())).json()

    response = await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["calendar_sync"]) == ("cancelled", "synced")
    assert calendar.removed == [uuid.UUID(created["id"])]


@pytest.mark.parametrize(("failure", "shown"), FAILURES)
async def test_a_calendar_failure_never_undoes_a_cancellation(
    as_layla: AsyncClient, calendar: FakeCalendar, failure: str, shown: str
) -> None:
    created = (await as_layla.post(BOOKINGS, json=booking())).json()
    make_failure(calendar, failure)

    response = await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["calendar_sync"]) == ("cancelled", shown)
    stored = (await as_layla.get(f"{BOOKINGS}/{created['id']}")).json()
    assert (stored["status"], stored["calendar_sync"]) == ("cancelled", shown)


async def test_cancelling_a_booking_made_before_sync_state_still_deletes_its_event(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory, calendar: FakeCalendar
) -> None:
    legacy = await make_booking(layla, at(14), at(15))

    response = await as_layla.delete(f"{BOOKINGS}/{legacy.id}")

    assert response.json()["calendar_sync"] == "synced"
    assert calendar.removed == [legacy.id]


async def test_cancelling_again_asks_google_to_delete_again(
    as_layla: AsyncClient, calendar: FakeCalendar
) -> None:
    created = (await as_layla.post(BOOKINGS, json=booking())).json()

    first = await as_layla.delete(f"{BOOKINGS}/{created['id']}")
    again = await as_layla.delete(f"{BOOKINGS}/{created['id']}")

    assert first.status_code == again.status_code == 200
    assert calendar.removed == [uuid.UUID(created["id"])] * 2


async def test_an_ended_booking_cannot_be_cancelled_and_google_is_not_asked(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory, calendar: FakeCalendar
) -> None:
    ended = await make_booking(layla, at(10, day=-8), at(11, day=-8))  # base_day() is +7

    response = await as_layla.delete(f"{BOOKINGS}/{ended.id}")

    assert response.status_code == 409
    assert calendar.removed == []


# --- Re-syncing -------------------------------------------------------------------------


async def test_resync_creates_the_event_of_a_confirmed_booking_and_changes_nothing_else(
    as_layla: AsyncClient, calendar: FakeCalendar
) -> None:
    calendar.outcome = PERMANENT
    created = (await as_layla.post(BOOKINGS, json=booking())).json()
    assert created["calendar_sync"] == "failed"
    calendar.outcome = SYNCED
    calendar.created.clear()

    response = await as_layla.post(f"{BOOKINGS}/{created['id']}/calendar-sync")

    assert response.status_code == 200
    assert response.json()["calendar_sync"] == "synced"
    assert [details.booking_id for details in calendar.created] == [uuid.UUID(created["id"])]
    assert calendar.removed == []
    stored = (await as_layla.get(f"{BOOKINGS}/{created['id']}")).json()
    assert stored == created | {"calendar_sync": "synced"}


async def test_resync_deletes_the_event_of_a_cancelled_booking(
    as_layla: AsyncClient, calendar: FakeCalendar
) -> None:
    created = (await as_layla.post(BOOKINGS, json=booking())).json()
    await as_layla.delete(f"{BOOKINGS}/{created['id']}")
    calendar.created.clear()
    calendar.removed.clear()

    response = await as_layla.post(f"{BOOKINGS}/{created['id']}/calendar-sync")

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["calendar_sync"]) == ("cancelled", "synced")
    assert calendar.removed == [uuid.UUID(created["id"])]
    assert calendar.created == []


async def test_resync_is_only_for_your_own_bookings(
    as_layla: AsyncClient, as_omar: AsyncClient, client: AsyncClient, calendar: FakeCalendar
) -> None:
    created = (await as_layla.post(BOOKINGS, json=booking())).json()
    calendar.created.clear()
    path = f"{BOOKINGS}/{created['id']}/calendar-sync"

    assert (await as_omar.post(path)).status_code == 404  # same answer as a missing booking
    assert (await as_layla.post(f"{BOOKINGS}/{uuid.uuid4()}/calendar-sync")).status_code == 404
    assert (await client.post(path)).status_code == 401

    assert calendar.created == []
    assert calendar.removed == []


# --- With the real sync code ------------------------------------------------------------


async def test_without_google_settings_nothing_is_sent_and_responses_say_so(
    as_layla: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> tuple[int, bytes]:
        raise AssertionError("Google must not be contacted")

    monkeypatch.setattr(google_calendar, "_https", refuse)

    created = await as_layla.post(BOOKINGS, json=booking())
    resynced = await as_layla.post(f"{BOOKINGS}/{created.json()['id']}/calendar-sync")
    cancelled = await as_layla.delete(f"{BOOKINGS}/{created.json()['id']}")

    assert created.status_code == 201
    for response in (created, resynced, cancelled):
        assert response.json()["calendar_sync"] == "disabled"


async def test_google_gets_title_room_times_and_booking_id_but_nothing_about_the_booker(
    as_layla: AsyncClient,
    use_settings: SettingsSetter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_room: RoomFactory,
) -> None:
    """With the real sync code: the event holds only what everyone may see, and no
    booker name, booker email or private description reaches Google in any request."""
    client_file = tmp_path / "client.json"
    client_file.write_text(
        json.dumps({"installed": {"client_id": "test-client", "client_secret": "test-secret"}})
    )
    use_settings(
        google_calendar_id="test@group.calendar.google.com",
        google_oauth_client_file=client_file,
        google_oauth_refresh_token="test-refresh-token",
    )
    sent: list[tuple[str, str, str, bytes | None]] = []

    def scripted(
        host: str, method: str, path: str, *, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, bytes]:
        sent.append((host, method, path, body))
        if host == google_calendar.TOKEN_HOST:
            return 200, b'{"access_token": "test-access-token"}'
        return 200, b"{}"

    monkeypatch.setattr(google_calendar, "_https", scripted)
    room = await make_room(name="Board Room", capacity=12)

    response = await as_layla.post(
        BOOKINGS, json=booking(room.id) | {"description": "Private salary notes"}
    )
    cancelled = await as_layla.delete(f"{BOOKINGS}/{response.json()['id']}")

    assert response.status_code == 201
    assert response.json()["calendar_sync"] == cancelled.json()["calendar_sync"] == "synced"
    assert [(host, method) for host, method, _, _ in sent] == [
        ("oauth2.googleapis.com", "POST"),
        ("www.googleapis.com", "POST"),  # create
        ("oauth2.googleapis.com", "POST"),
        ("www.googleapis.com", "DELETE"),  # cancel
    ]
    booking_id = response.json()["id"]
    events = "/calendar/v3/calendars/test%40group.calendar.google.com/events"
    assert sent[1][2] == events
    assert sent[3][2] == f"{events}/{google_calendar.event_id(uuid.UUID(booking_id))}"
    assert json.loads(sent[1][3] or b"") == {
        "id": google_calendar.event_id(uuid.UUID(booking_id)),
        "summary": "Design review",
        "location": "Board Room",
        "start": {"dateTime": iso(at(10)), "timeZone": "Asia/Kuwait"},
        "end": {"dateTime": iso(at(11)), "timeZone": "Asia/Kuwait"},
        "extendedProperties": {"private": {"mrb_booking_id": booking_id}},
    }
    everything_sent = " ".join(f"{path} {(body or b'').decode()}" for _, _, path, body in sent)
    for private in ("Layla Test", "layla@example.com", "Private salary notes"):
        assert private not in everything_sent
