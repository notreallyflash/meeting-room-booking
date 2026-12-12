"""F3: an event Google commits after its booking was cancelled is found and deleted.

Google is a fake throughout (no real calls). The database is the test database, at 0011.
"""

# Fixtures imported from other test modules appear again as test parameters.
# ruff: noqa: F811

import http.client
import ssl
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import calendar_sync, google_calendar
from app.google_calendar import GoogleCalendarSync, Outcome, SentButUnanswered
from tests.test_calendar_sync_state import (  # noqa: F401
    FakeCalendar,
    execute,
    layla,
    new_booking,
    sessions,
)
from tests.test_google_calendar import (  # noqa: F401
    DETAILS,
    TOKEN_OK,
    FakeGoogle,
    client_file,
    google,
    sync,
)

UNKNOWN = Outcome(ok=False, reason="no answer (TimeoutError)", unknown=True)
WINDOW = calendar_sync._verify_window_seconds


async def verify_row(engine: AsyncEngine, booking_id: uuid.UUID) -> dict[str, object]:
    async with engine.connect() as conn:
        found = (
            await conn.execute(
                text(
                    "SELECT desired, state, attempts, verify_absent_until - now() AS window,"
                    " next_attempt_at - now() AS due_in FROM calendar_sync WHERE booking_id = :id"
                ),
                {"id": booking_id},
            )
        ).one()
    return dict(found._mapping)


async def cancel(sessions: async_sessionmaker[AsyncSession], booking_id: uuid.UUID) -> None:
    async with sessions() as db:
        await calendar_sync.mark_absent(db, booking_id)
        await db.commit()


async def due_now(engine: AsyncEngine) -> None:
    await execute(engine, "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s'")


# --- Which failures leave a create's outcome unknown -------------------------------------


def test_a_failure_to_connect_proves_nothing_was_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    class Refused:
        def __init__(self, *args: object, **kwargs: object) -> None: ...

        def connect(self) -> None:
            raise ConnectionRefusedError

        def close(self) -> None: ...

    monkeypatch.setattr(google_calendar.http.client, "HTTPSConnection", Refused)
    with pytest.raises(ConnectionRefusedError):  # an ordinary network error: not unknown
        google_calendar._https("h", "POST", "/x", body=b"{}", headers={})


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionResetError(), ssl.SSLError()])
def test_no_answer_after_sending_is_unknown(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    class Silent:
        def __init__(self, *args: object, **kwargs: object) -> None: ...

        def connect(self) -> None: ...

        def request(self, *args: object, **kwargs: object) -> None: ...

        def getresponse(self) -> object:
            raise error

        def close(self) -> None: ...

    monkeypatch.setattr(google_calendar.http.client, "HTTPSConnection", Silent)
    with pytest.raises(SentButUnanswered):
        google_calendar._https("h", "POST", "/x", body=b"{}", headers={})


async def test_only_a_create_can_be_unknown(sync: GoogleCalendarSync, google: FakeGoogle) -> None:
    google.reply(TOKEN_OK, SentButUnanswered("TimeoutError"))
    created = await sync.ensure_event(DETAILS)
    assert (created.ok, created.permanent, created.unknown) == (False, False, True)

    google.reply(SentButUnanswered("TimeoutError"))
    deleted = await sync.remove_event(DETAILS.booking_id)
    assert (deleted.ok, deleted.unknown) == (False, False)  # deleting again is harmless


@pytest.mark.parametrize(("status", "unknown"), [(500, True), (503, True), (400, False)])
async def test_a_server_error_on_create_is_unknown_a_refusal_is_not(
    sync: GoogleCalendarSync,
    google: FakeGoogle,
    status: int,
    unknown: bool,
) -> None:
    google.reply(TOKEN_OK, (status, {"error": {"errors": [{"reason": "backendError"}]}}))
    assert (await sync.ensure_event(DETAILS)).unknown is unknown


def test_sent_but_unanswered_is_still_a_retryable_network_error() -> None:
    assert issubclass(SentButUnanswered, http.client.HTTPException)
    assert not issubclass(SentButUnanswered, OSError)


# --- The late event, end to end ------------------------------------------------------------


async def test_a_late_event_after_cancellation_is_found_and_deleted(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
) -> None:
    booking_id = await new_booking()
    calendar = FakeCalendar(outcome=UNKNOWN)

    # 1. The create times out after sending: Google may still commit it.
    await calendar_sync.run_once(sessions, calendar)
    first = await verify_row(engine, booking_id)
    assert first["state"] == "pending"
    assert timedelta(seconds=WINDOW - 60) < first["window"] <= timedelta(seconds=WINDOW)

    # 2. Cancelled; the deletion finds nothing yet (404 is "ok" for a delete).
    await cancel(sessions, booking_id)
    calendar.outcome = Outcome(ok=True)
    await calendar_sync.run_once(sessions, calendar)
    after_delete = await verify_row(engine, booking_id)
    assert after_delete["state"] == "synced"  # what the booking shows: done
    assert timedelta(seconds=100) < after_delete["due_in"] <= timedelta(seconds=120)
    assert await calendar_sync.run_once(sessions, calendar) == 0  # not due before then

    # 3. About two minutes later: the deletion again, which removes a late event.
    await due_now(engine)
    calls = len(calendar.calls)
    assert await calendar_sync.run_once(sessions, calendar) == 1
    assert calendar.calls[calls:] == [("delete", booking_id)]
    second = await verify_row(engine, booking_id)
    assert second["state"] == "synced"
    assert abs(second["due_in"] - second["window"]) < timedelta(seconds=1)  # at the window's end

    # 4. At the end of the window: once more, then no more checks.
    await execute(
        engine,
        "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s',"
        " verify_absent_until = now() - interval '1 s'",
    )
    assert await calendar_sync.run_once(sessions, calendar) == 1
    assert (await verify_row(engine, booking_id))["window"] is None
    await due_now(engine)
    assert await calendar_sync.run_once(sessions, calendar) == 0


async def test_an_unknown_create_cut_short_by_a_cancellation_still_opens_the_window(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
) -> None:
    """The create is sent, the booking is cancelled meanwhile (revision + 1), then the
    create's result comes back unknown. Superseded, but the event may still appear."""
    booking_id = await new_booking()
    [claim] = await calendar_sync.claim_due(sessions, 10)
    await cancel(sessions, booking_id)

    assert await calendar_sync.record(sessions, claim, UNKNOWN) == "pending"

    found = await verify_row(engine, booking_id)
    assert (found["desired"], found["state"]) == ("absent", "pending")
    assert found["window"] is not None
    await calendar_sync.run_once(sessions, FakeCalendar())  # the deletion, then checks
    assert (await verify_row(engine, booking_id))["state"] == "synced"
    assert (await verify_row(engine, booking_id))["window"] is not None


async def test_a_known_live_event_needs_no_checks(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
) -> None:
    """Unknown, then a retry confirms the event (409 and ours, or 200): it exists and is
    known, so a later cancellation's deletion removes it with no window needed."""
    booking_id = await new_booking()
    calendar = FakeCalendar(outcomes=[UNKNOWN, Outcome(ok=True)])
    await calendar_sync.run_once(sessions, calendar)
    await due_now(engine)
    await calendar_sync.run_once(sessions, calendar)

    assert (await verify_row(engine, booking_id))["window"] is None


async def test_taking_over_an_expired_lease_opens_the_window(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
) -> None:
    booking_id = await new_booking()
    # A process claimed it, sent the create, and stopped: its lease has expired.
    await execute(
        engine,
        "UPDATE calendar_sync SET lease_token = gen_random_uuid(),"
        " lease_expires_at = now() - interval '1 s'",
    )
    await cancel(sessions, booking_id)

    await calendar_sync.run_once(sessions, FakeCalendar())

    found = await verify_row(engine, booking_id)
    assert found["state"] == "synced"
    assert found["window"] is not None  # checked again, as for any unknown create


async def test_a_failed_check_is_retried_without_changing_what_the_booking_shows(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
) -> None:
    booking_id = await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=UNKNOWN))
    await cancel(sessions, booking_id)
    await calendar_sync.run_once(sessions, FakeCalendar())
    failing = FakeCalendar(outcome=Outcome(ok=False, reason="503 backendError"))

    for attempt in range(1, calendar_sync.MAX_ATTEMPTS):
        await due_now(engine)
        await calendar_sync.run_once(sessions, failing)
        found = await verify_row(engine, booking_id)
        assert (found["state"], found["attempts"]) == ("synced", attempt)
        assert found["window"] is not None

    await due_now(engine)
    await calendar_sync.run_once(sessions, failing)  # the last allowed: checks stop
    found = await verify_row(engine, booking_id)
    assert (found["state"], found["window"]) == ("synced", None)


async def test_the_claim_still_uses_the_index_with_rows_being_checked(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SET enable_seqscan = off"))
        plan = "\n".join(
            row[0]
            for row in await conn.execute(
                text(
                    "EXPLAIN SELECT booking_id FROM calendar_sync"
                    " WHERE (state = 'pending' AND next_attempt_at <= now())"
                    " OR (lease_expires_at IS NOT NULL AND lease_expires_at <= now())"
                    " OR (verify_absent_until IS NOT NULL AND next_attempt_at <= now()"
                    "     AND lease_expires_at IS NULL)"
                    " ORDER BY next_attempt_at LIMIT 10"
                )
            )
        )
    assert "ix_calendar_sync_due" in plan, plan
