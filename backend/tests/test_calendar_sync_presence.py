"""F2: an event deleted by hand in Google Calendar is found, and restored under its own id.

Google is a fake throughout (no real calls): the HTTP fake of test_google_calendar.py for
the client, FakeCalendar for the worker. The database is the test database.
"""

# Fixtures imported from other test modules appear again as test parameters.
# ruff: noqa: F811

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import calendar_sync
from app.google_calendar import EventDetails, GoogleCalendarSync, Outcome, Presence
from app.models import Employee
from tests.conftest import BookingFactory, at, make_settings
from tests.test_calendar_sync_state import (  # noqa: F401
    FakeCalendar,
    execute,
    layla,
    make_due,
    new_booking,
    row,
    sessions,
)
from tests.test_google_calendar import (  # noqa: F401
    BOOKING_ID,
    EVENT_ID,
    EVENTS_PATH,
    TOKEN_OK,
    FakeGoogle,
    client_file,
    event,
    google,
    google_error,
    google_settings,
    shown,
    sync,
)

FUTURE = EventDetails(
    booking_id=BOOKING_ID,
    title="Design review",
    start_at=datetime.now(UTC) + timedelta(days=2),
    end_at=datetime.now(UTC) + timedelta(days=2, hours=1),
    room_name="Classroom",
)


@pytest.fixture
def restoring(client_file: Path) -> GoogleCalendarSync:  # noqa: D103
    settings = make_settings(**google_settings(client_file, google_calendar_restore_deleted=True))
    return GoogleCalendarSync(settings)


@pytest.fixture(autouse=True)
def checks_every_hour() -> None:
    """The default interval, and no memory of an earlier round between tests."""
    calendar_sync.configure(
        verify_window_minutes=calendar_sync._verify_window_seconds // 60, check_every_minutes=60
    )
    calendar_sync._last_check_round = None


# --- The client: what a check finds ---------------------------------------------------


async def test_a_live_event_of_this_booking_is_present(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, (200, event()))
    assert await sync.check_event(BOOKING_ID) == "present"
    assert [(c.method, c.path) for c in google.calls[1:]] == [("GET", f"{EVENTS_PATH}/{EVENT_ID}")]


async def test_a_cancelled_event_is_deleted(sync: GoogleCalendarSync, google: FakeGoogle) -> None:
    google.reply(TOKEN_OK, (200, event(status="cancelled")))
    assert await sync.check_event(BOOKING_ID) == "deleted"


@pytest.mark.parametrize("status", [404, 410])
async def test_a_missing_event_in_a_readable_calendar_is_deleted(
    sync: GoogleCalendarSync, google: FakeGoogle, status: int
) -> None:
    google.reply(TOKEN_OK, google_error(status, "notFound"), (200, {"items": []}))
    assert await sync.check_event(BOOKING_ID) == "deleted"


async def test_a_missing_event_in_an_unreadable_calendar_tells_nothing(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, google_error(404, "notFound"), google_error(404, "notFound"))
    assert await sync.check_event(BOOKING_ID) is None


async def test_an_event_of_another_booking_is_foreign(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, (200, event(booking_id=uuid.uuid4())))
    assert await sync.check_event(BOOKING_ID) == "foreign"


@pytest.mark.parametrize("reply", [google_error(500, "backendError"), TimeoutError()])
async def test_a_google_error_or_network_failure_tells_nothing(
    sync: GoogleCalendarSync, google: FakeGoogle, reply: object
) -> None:
    google.reply(TOKEN_OK, reply)
    assert await sync.check_event(BOOKING_ID) is None


# --- The client: restoring on create ------------------------------------------------------


async def test_without_the_setting_a_deleted_event_is_reported_not_restored(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, google_error(409, "duplicate"), (200, event(status="cancelled")))
    assert result(await sync.ensure_event(FUTURE)) == "failed (permanent)"
    assert [c.method for c in google.calls[1:]] == ["POST", "GET"]  # no PUT


async def test_with_the_setting_a_deleted_event_is_restored_under_its_own_id(
    restoring: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(
        TOKEN_OK,
        google_error(409, "duplicate"),
        (200, event(status="cancelled")),
        (200, event(status="confirmed")),
    )
    assert shown(await restoring.ensure_event(FUTURE)) == "synced"
    put = google.calls[-1]
    assert (put.method, put.path) == ("PUT", f"{EVENTS_PATH}/{EVENT_ID}")
    body = json.loads(put.body or b"")
    assert body["id"] == EVENT_ID  # the same id: never a second event
    assert body["status"] == "confirmed"
    assert body["extendedProperties"] == {"private": {"mrb_booking_id": str(BOOKING_ID)}}
    assert body["summary"] == "Design review" and body["location"] == "Classroom"


async def test_an_ended_booking_is_never_restored(
    restoring: GoogleCalendarSync, google: FakeGoogle
) -> None:
    past = EventDetails(
        booking_id=BOOKING_ID,
        title="Old",
        start_at=datetime.now(UTC) - timedelta(hours=2),
        end_at=datetime.now(UTC) - timedelta(hours=1),
        room_name="Classroom",
    )
    google.reply(TOKEN_OK, google_error(409, "duplicate"), (200, event(status="cancelled")))
    assert result(await restoring.ensure_event(past)) == "failed (permanent)"
    assert "PUT" not in [c.method for c in google.calls]


async def test_a_deleted_event_of_another_booking_is_never_restored(
    restoring: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(
        TOKEN_OK,
        google_error(409, "duplicate"),
        (200, event(booking_id=uuid.uuid4(), status="cancelled")),
    )
    assert result(await restoring.ensure_event(FUTURE)) == "failed (permanent)"
    assert "PUT" not in [c.method for c in google.calls]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (google_error(503, "backendError"), "failed"),  # retried later
        (google_error(403, "forbidden"), "failed (permanent)"),
        ((200, {"id": EVENT_ID, "status": "cancelled"}), "failed"),  # not brought back
    ],
)
async def test_a_restore_that_does_not_work_is_a_failure(
    restoring: GoogleCalendarSync, google: FakeGoogle, reply: object, expected: str
) -> None:
    google.reply(TOKEN_OK, google_error(409, "duplicate"), (200, event(status="cancelled")), reply)
    assert result(await restoring.ensure_event(FUTURE)) == expected


async def test_a_purged_event_whose_id_is_free_again_is_simply_created(
    restoring: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, (200, event()))  # the insert is accepted: same id, one event
    assert shown(await restoring.ensure_event(FUTURE)) == "synced"
    assert [c.method for c in google.calls[1:]] == ["POST"]


# --- The worker: presence checks ------------------------------------------------------------


@dataclass
class CheckingCalendar(FakeCalendar):
    """FakeCalendar that also answers presence checks with `presence`."""

    presence: Presence | None = "present"
    checked: list[uuid.UUID] = field(default_factory=list)
    check_delay: float = 0.0

    async def check_event(self, booking_id: uuid.UUID) -> Presence | None:
        self.checked.append(booking_id)
        if self.check_delay:
            await asyncio.sleep(self.check_delay)
        return self.presence


async def synced_booking(new_booking, engine: AsyncEngine) -> uuid.UUID:  # noqa: ANN001
    """A confirmed booking whose event exists, last confirmed long ago (due for a check)."""
    booking_id = await new_booking()
    await execute(
        engine,
        "UPDATE calendar_sync SET state = 'synced',"
        " last_attempt_at = now() - interval '2 hours' WHERE booking_id = :id",
        id=booking_id,
    )
    return booking_id


async def last_checked_ago(engine: AsyncEngine, booking_id: uuid.UUID) -> timedelta:
    async with engine.connect() as connection:
        return (
            await connection.execute(
                text("SELECT now() - last_attempt_at FROM calendar_sync WHERE booking_id = :id"),
                {"id": booking_id},
            )
        ).scalar_one()


async def test_a_present_event_stays_synced_and_is_not_checked_again_for_an_interval(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)
    calendar = CheckingCalendar(presence="present")

    assert await calendar_sync.check_present(sessions, calendar) == 1

    assert calendar.checked == [booking_id]
    assert (await row(engine, booking_id))["state"] == "synced"
    assert (await row(engine, booking_id))["leased"] is False
    assert await last_checked_ago(engine, booking_id) < timedelta(seconds=5)
    assert await calendar_sync.check_present(sessions, calendar, force=True) == 0  # not due


async def test_checks_run_at_most_once_a_round_interval(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    await synced_booking(new_booking, engine)
    calendar = CheckingCalendar()
    await calendar_sync.check_present(sessions, calendar)
    await synced_booking(new_booking, engine)

    assert await calendar_sync.check_present(sessions, calendar) == 0  # too soon
    assert await calendar_sync.check_present(sessions, calendar, force=True) == 1


async def test_a_check_interval_of_zero_turns_checks_off(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    await synced_booking(new_booking, engine)
    calendar_sync.configure(verify_window_minutes=15, check_every_minutes=0)
    calendar = CheckingCalendar()

    assert await calendar_sync.check_present(sessions, calendar, force=True) == 0
    assert calendar.checked == []


async def test_a_deleted_event_makes_the_row_pending_and_the_worker_restores_it(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)
    calendar = CheckingCalendar(presence="deleted")

    await calendar_sync.check_present(sessions, calendar)

    found = await row(engine, booking_id)
    assert (found["state"], found["attempts"], found["revision"]) == ("pending", 0, 1)
    assert found["last_error"] == "event deleted in Google Calendar"
    assert found["due_in"] <= timedelta(0)
    # The normal create follows (here the fake restores it): synced again, same revision.
    assert await calendar_sync.run_once(sessions, calendar) == 1
    assert calendar.calls == [("create", booking_id)]
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_an_id_holding_another_event_fails_the_booking(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)

    await calendar_sync.check_present(sessions, CheckingCalendar(presence="foreign"))

    found = await row(engine, booking_id)
    assert found["state"] == "failed"
    assert "not this booking's" in str(found["last_error"])


async def test_a_check_that_cannot_tell_changes_nothing_but_waits_an_interval(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)
    before = await row(engine, booking_id)

    await calendar_sync.check_present(sessions, CheckingCalendar(presence=None))

    after = await row(engine, booking_id)
    assert {k: after[k] for k in ("state", "revision", "attempts", "last_error", "leased")} == {
        k: before[k] for k in ("state", "revision", "attempts", "last_error", "leased")
    }
    assert await last_checked_ago(engine, booking_id) < timedelta(seconds=5)


async def test_a_check_that_raises_releases_the_lease(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)

    class Broken(CheckingCalendar):
        async def check_event(self, booking_id: uuid.UUID) -> Presence | None:
            raise RuntimeError("bug")

    assert await calendar_sync.check_present(sessions, Broken()) == 1
    found = await row(engine, booking_id)
    assert (found["state"], found["leased"]) == ("synced", False)


async def test_only_upcoming_confirmed_synced_events_are_checked(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    layla: Employee,
    make_booking: BookingFactory,
    new_booking,
) -> None:
    due = await synced_booking(new_booking, engine)
    pending = await new_booking()  # its create has not happened yet
    past = await make_booking(layla, at(9, day=-10), at(10, day=-10))
    cancelled = await make_booking(layla, at(9, day=20), at(10, day=20), status="cancelled")
    windowed = await synced_booking(new_booking, engine)
    for booking_id in (past.id, cancelled.id):
        async with sessions() as db:
            await calendar_sync.mark_present(db, booking_id)
            await db.commit()
    await execute(
        engine,
        "UPDATE calendar_sync SET state = 'synced', last_attempt_at = now() - interval '2 hours'"
        " WHERE booking_id IN (:past, :cancelled)",
        past=past.id,
        cancelled=cancelled.id,
    )
    await execute(
        engine,
        "UPDATE calendar_sync SET verify_absent_until = now() + interval '5 minutes'"
        " WHERE booking_id = :id",
        id=windowed,
    )
    calendar = CheckingCalendar()

    await calendar_sync.check_present(sessions, calendar)

    assert calendar.checked == [due]
    assert pending not in calendar.checked


async def test_the_longest_unchecked_events_go_first_and_a_round_is_bounded(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    ids = [await synced_booking(new_booking, engine) for _ in range(calendar_sync.CHECK_BATCH + 2)]
    oldest = ids[-1]
    await execute(
        engine,
        "UPDATE calendar_sync SET last_attempt_at = now() - interval '9 hours'"
        " WHERE booking_id = :id",
        id=oldest,
    )
    calendar = CheckingCalendar()

    assert await calendar_sync.check_present(sessions, calendar) == calendar_sync.CHECK_BATCH
    assert oldest in calendar.checked


async def test_a_cancellation_during_a_check_wins_and_its_deletion_follows(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)
    calendar = CheckingCalendar(presence="deleted", check_delay=0.3)

    checking = asyncio.create_task(calendar_sync.check_present(sessions, calendar))
    await asyncio.sleep(0.1)
    async with sessions() as db:  # the employee cancels while the check runs
        await calendar_sync.mark_absent(db, booking_id)
        await db.commit()
    await checking

    found = await row(engine, booking_id)
    assert (found["desired"], found["state"], found["revision"]) == ("absent", "pending", 2)
    assert found["last_error"] is None  # the check's finding was not written over it
    assert found["leased"] is False
    await calendar_sync.run_once(sessions, calendar)
    assert calendar.calls == [("delete", booking_id)]  # no restore, the deletion runs
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_a_manual_retry_during_a_check_wins(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await synced_booking(new_booking, engine)
    calendar = CheckingCalendar(presence="foreign", check_delay=0.3)

    checking = asyncio.create_task(calendar_sync.check_present(sessions, calendar))
    await asyncio.sleep(0.1)
    await execute(
        engine,
        "UPDATE calendar_sync SET revision = revision + 1, state = 'pending'"
        " WHERE booking_id = :id",
        id=booking_id,
    )
    await checking

    found = await row(engine, booking_id)
    assert (found["state"], found["revision"]) == ("pending", 2)  # not marked failed


async def test_concurrent_rounds_check_each_event_exactly_once(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    ids = [await synced_booking(new_booking, engine) for _ in range(4)]
    calendars = [CheckingCalendar(check_delay=0.2) for _ in range(3)]

    counts = await asyncio.gather(
        *(calendar_sync.check_present(sessions, c, force=True) for c in calendars)
    )

    checked = [booking for c in calendars for booking in c.checked]
    assert sorted(checked) == sorted(ids)  # each once, none twice
    assert sum(counts) == 4


async def test_an_expired_check_lease_is_taken_over_by_the_normal_worker(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    """A process that stopped mid-check leaves a lease; once expired, the row is due
    like any other and the create confirms (or restores) the event."""
    booking_id = await synced_booking(new_booking, engine)
    claims = await calendar_sync.claim_checks(sessions, 5)
    assert [c.booking_id for c in claims] == [booking_id]
    await execute(
        engine,
        "UPDATE calendar_sync SET lease_expires_at = now() - interval '1 s' WHERE booking_id = :id",
        id=booking_id,
    )
    calendar = CheckingCalendar()

    assert await calendar_sync.run_once(sessions, calendar) == 1
    assert calendar.calls == [("create", booking_id)]
    found = await row(engine, booking_id)
    assert (found["state"], found["leased"]) == ("synced", False)
    # The stale check's result is discarded: its lease is gone.
    assert await calendar_sync.record_check(sessions, claims[0], "deleted") == "pending"
    assert (await row(engine, booking_id))["state"] == "synced"


def result(outcome: Outcome) -> str:
    """synced, failed (retried later) or failed (permanent)."""
    if outcome.ok:
        return "synced"
    return "failed (permanent)" if outcome.permanent else "failed"
