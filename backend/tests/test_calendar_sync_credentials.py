"""FS-7 C2: Google refusing the shared credentials is not a booking's failure.

When the refresh token is expired or revoked, no Calendar call is made at all. Such an
outcome must not use up a booking's attempts or mark it failed, and health must say
"degraded" for as long as it lasts, although every waiting row is scheduled in the future.

Google is a fake throughout (no real calls). The database is the test database.
"""

# Fixtures imported from other test modules appear again as test parameters.
# ruff: noqa: F811

import http.client
import json
import ssl
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import calendar_sync
from app.calendar_sync import Backlog, Monitor, measure, status
from app.google_calendar import GoogleCalendarSync, Outcome
from tests.conftest import SettingsSetter
from tests.test_calendar_sync_state import (  # noqa: F401
    PERMANENT,
    SYNCED,
    TRANSIENT,
    FakeCalendar,
    execute,
    layla,
    make_due,
    new_booking,
    retry,
    row,
    sessions,
)
from tests.test_google_calendar import (  # noqa: F401
    BOOKING_ID,
    DETAILS,
    TOKEN_OK,
    FakeGoogle,
    client_file,
    event,
    google,
    google_error,
    sync,
)

REFUSED = Outcome(
    ok=False, reason="token refresh answered 400 invalid_grant (reconnect)", credentials=True
)
INVALID_GRANT = (400, {"error": "invalid_grant", "error_description": "Token has been revoked."})
LONGEST = calendar_sync.BACKOFF_SECONDS[-1]


@pytest.fixture(autouse=True)
def fresh_monitor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Monitor]:
    """A process whose worker is running and has, so far, nothing to complain about."""
    fresh = Monitor(
        running=True,
        heartbeat_at=time.monotonic(),
        backlog=Backlog(pending=0, failed=0, oldest_due_seconds=0),
    )
    monkeypatch.setattr(calendar_sync, "monitor", fresh)
    yield fresh


def is_longest_delay(due_in: object) -> bool:
    """The longest backoff, with its +-10% jitter."""
    assert isinstance(due_in, timedelta)
    return timedelta(seconds=LONGEST * 0.89) < due_in < timedelta(seconds=LONGEST * 1.11)


# --- Telling a refusal of the credentials from every other failure ---------------------------


@pytest.mark.parametrize(
    "reply",
    [
        INVALID_GRANT,
        (400, {"error": "unauthorized_client"}),
        (401, {"error": "invalid_client", "error_description": "The OAuth client was not found."}),
    ],
    ids=["invalid_grant", "unauthorized_client", "invalid_client"],
)
async def test_a_refresh_google_refuses_is_a_credentials_failure(
    sync: GoogleCalendarSync, google: FakeGoogle, reply: object
) -> None:
    google.reply(reply)

    outcome = await sync.ensure_event(DETAILS)

    assert (outcome.ok, outcome.credentials, outcome.permanent) == (False, True, False)
    assert not outcome.unknown  # nothing was sent to the calendar
    assert [call.host for call in google.calls] == ["oauth2.googleapis.com"]


@pytest.mark.parametrize(
    "reply",
    [
        (500, {"error": "internal_failure"}),
        (503, {}),
        (429, {"error": "rate_limit_exceeded"}),
        # The same word, but not as the answer the protocol gives for it.
        (500, {"error": "invalid_grant"}),
        (403, {"error": "invalid_grant"}),
        # A refused request that says nothing about the credentials.
        (400, {"error": "invalid_request"}),
        (400, {"error_description": "invalid_grant"}),
        (400, {}),
        (200, {"token_type": "Bearer"}),  # answered, but without a token
        TimeoutError("timed out"),
        ConnectionRefusedError(),
        ssl.SSLError("certificate verify failed"),
        http.client.RemoteDisconnected("closed"),
    ],
)
async def test_a_refresh_that_fails_otherwise_is_an_ordinary_retryable_failure(
    sync: GoogleCalendarSync, google: FakeGoogle, reply: object
) -> None:
    google.reply(reply)

    outcome = await sync.remove_event(BOOKING_ID)

    assert (outcome.ok, outcome.credentials, outcome.permanent) == (False, False, False)


@pytest.mark.parametrize(
    ("replies", "permanent"),
    [
        ([TOKEN_OK, google_error(503, "backendError")], False),
        ([TOKEN_OK, google_error(403, "rateLimitExceeded")], False),
        ([TOKEN_OK, google_error(400, "invalid")], True),
        ([TOKEN_OK, google_error(403, "forbidden")], True),
        # A reason that only looks like the token endpoint's: this is the Calendar API.
        ([TOKEN_OK, google_error(400, "invalid_grant")], True),
        # The API refusing two fresh tokens is not the token endpoint refusing the grant.
        (
            [TOKEN_OK, google_error(401, "authError"), TOKEN_OK, google_error(401, "authError")],
            False,
        ),
        ([TOKEN_OK, TimeoutError("timed out")], False),
    ],
)
async def test_calendar_api_failures_keep_their_classification(
    sync: GoogleCalendarSync, google: FakeGoogle, replies: list[object], permanent: bool
) -> None:
    google.reply(*replies)

    outcome = await sync.ensure_event(DETAILS)

    assert (outcome.ok, outcome.credentials, outcome.permanent) == (False, False, permanent)


async def test_a_refusal_after_the_api_rejected_the_cached_token_is_a_credentials_failure(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    """The access token stops working (401), and the refresh for a new one is refused."""
    google.reply(TOKEN_OK, google_error(401, "authError"), INVALID_GRANT)

    outcome = await sync.remove_event(BOOKING_ID)

    assert (outcome.ok, outcome.credentials, outcome.permanent) == (False, True, False)


async def test_a_success_is_not_a_credentials_failure(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, (200, event()))
    assert await sync.ensure_event(DETAILS) == Outcome(ok=True)


# --- What is stored: pending, no attempt counted, the longest delay -------------------------


async def test_refused_credentials_leave_the_row_pending_without_counting_an_attempt(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    booking_id = await new_booking()
    calendar = FakeCalendar(outcome=REFUSED)

    assert await calendar_sync.run_once(sessions, calendar) == 1

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["leased"]) == ("pending", 0, False)
    assert stored["last_error"] == REFUSED.reason
    assert is_longest_delay(stored["due_in"])
    # No busy loop: nothing is due again until then, round after round.
    for _ in range(3):
        assert await calendar_sync.run_once(sessions, calendar) == 0
    assert len(calendar.calls) == 1


async def test_refused_credentials_never_fail_the_row_however_long_they_last(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    booking_id = await new_booking()
    calendar = FakeCalendar(outcome=REFUSED)

    for _ in range(calendar_sync.MAX_ATTEMPTS + 4):  # well past the ordinary budget
        await make_due(engine)
        assert await calendar_sync.run_once(sessions, calendar) == 1

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"]) == ("pending", 0)
    assert is_longest_delay(stored["due_in"])

    # The account is reconnected: the very next attempt syncs it.
    calendar.outcome = SYNCED
    await make_due(engine)
    assert await calendar_sync.run_once(sessions, calendar) == 1
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == ("synced", 0, None)


async def test_ordinary_failures_are_counted_as_before_around_a_refusal(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    booking_id = await new_booking()
    calendar = FakeCalendar(outcomes=[TRANSIENT, TRANSIENT, REFUSED, TRANSIENT])

    for attempts, seconds in ((1, 30), (2, 60)):
        await make_due(engine)
        await calendar_sync.run_once(sessions, calendar)
        stored = await row(engine, booking_id)
        assert (stored["state"], stored["attempts"]) == ("pending", attempts)
        assert (
            timedelta(seconds=seconds * 0.89) < stored["due_in"] < timedelta(seconds=seconds * 1.11)
        )

    # The refusal neither adds to the count nor resets it.
    await make_due(engine)
    await calendar_sync.run_once(sessions, calendar)
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"]) == ("pending", 2)
    assert is_longest_delay(stored["due_in"])

    # And the next ordinary failure carries on where the count stood: the third, 120 s.
    await make_due(engine)
    await calendar_sync.run_once(sessions, calendar)
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == (
        "pending",
        3,
        TRANSIENT.reason,
    )
    assert timedelta(seconds=106) < stored["due_in"] < timedelta(seconds=134)


async def test_ordinary_and_permanent_failures_still_end_as_before(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    fresh_monitor: Monitor,
) -> None:  # noqa: ANN001
    worn_out, refused_for_good = await new_booking(), await new_booking()
    await execute(
        engine,
        "UPDATE calendar_sync SET next_attempt_at = now() + interval '1 hour'"
        " WHERE booking_id = :id",
        id=refused_for_good,
    )
    for _ in range(calendar_sync.MAX_ATTEMPTS):
        await execute(
            engine,
            "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s'"
            " WHERE booking_id = :id",
            id=worn_out,
        )
        await calendar_sync.run_once(sessions, FakeCalendar(outcome=TRANSIENT))
    stored = await row(engine, worn_out)
    assert (stored["state"], stored["attempts"]) == ("failed", calendar_sync.MAX_ATTEMPTS)

    await execute(
        engine,
        "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s' WHERE booking_id = :id",
        id=refused_for_good,
    )
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=PERMANENT))
    stored = await row(engine, refused_for_good)
    assert (stored["state"], stored["attempts"]) == ("failed", 1)
    # Neither said anything about the credentials.
    assert fresh_monitor.credentials_rejected is False


async def test_a_refused_check_for_a_late_event_keeps_the_deletion_and_its_attempts(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    """A synced deletion being checked again (F3) stays synced, and the check stays owed."""
    booking_id = await new_booking()
    await execute(
        engine,
        "UPDATE calendar_sync SET desired = 'absent', state = 'synced', attempts = 2,"
        " verify_absent_until = now() + interval '1 hour',"
        " next_attempt_at = now() - interval '1 s'",
    )

    assert await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED)) == 1

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["leased"]) == ("synced", 2, False)
    assert is_longest_delay(stored["due_in"])


async def test_a_manual_retry_during_refused_credentials_stays_pending(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    """The owner's "Try again" (unchanged) gets one attempt at once; it is refused too,
    and the row waits like the others instead of failing."""
    booking_id = await new_booking()
    calendar = FakeCalendar(outcome=REFUSED)
    await calendar_sync.run_once(sessions, calendar)

    await retry(sessions, booking_id)
    assert await calendar_sync.sync_now(sessions, calendar, booking_id) == "pending"

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["revision"]) == ("pending", 0, 2)
    assert is_longest_delay(stored["due_in"])
    assert len(calendar.calls) == 2


# --- Leases and revisions -----------------------------------------------------------------


async def test_a_refusal_reported_after_the_lease_was_taken_over_writes_nothing(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    booking_id = await new_booking()
    stalled = await calendar_sync.claim_one(sessions, booking_id)
    assert stalled is not None
    await execute(engine, "UPDATE calendar_sync SET lease_expires_at = now() - interval '1 s'")
    successor = await calendar_sync.claim_one(sessions, booking_id)
    assert successor is not None

    assert await calendar_sync.record(sessions, stalled, REFUSED) == "pending"

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"], stored["leased"]) == (
        "pending",
        0,
        None,
        True,  # still the successor's
    )
    assert stored["due_in"] <= timedelta(0)  # not pushed half an hour away
    assert await calendar_sync.record(sessions, successor, SYNCED) == "synced"
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_a_stale_refusal_cannot_overwrite_a_newer_success(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    booking_id = await new_booking()
    stalled = await calendar_sync.claim_one(sessions, booking_id)
    assert stalled is not None
    await execute(engine, "UPDATE calendar_sync SET lease_expires_at = now() - interval '1 s'")
    successor = await calendar_sync.claim_one(sessions, booking_id)
    assert successor is not None
    assert await calendar_sync.record(sessions, successor, SYNCED) == "synced"
    before = await row(engine, booking_id)

    assert await calendar_sync.record(sessions, stalled, REFUSED) == "pending"  # "not mine"

    after = await row(engine, booking_id)
    assert (after["state"], after["attempts"], after["last_error"], after["leased"]) == (
        "synced",
        0,
        None,
        False,
    )
    assert after["revision"] == before["revision"]


async def test_a_refusal_for_an_older_revision_does_not_delay_the_newer_request(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    """The attempt started before a manual retry: the retry's fresh start stands, due at
    once, exactly as for any other late result."""
    booking_id = await new_booking()
    await execute(engine, "UPDATE calendar_sync SET attempts = 5, last_error = 'earlier'")
    running = await calendar_sync.claim_one(sessions, booking_id)
    assert running is not None
    await retry(sessions, booking_id)

    assert await calendar_sync.record(sessions, running, REFUSED) == "pending"

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"], stored["leased"]) == (
        "pending",
        0,
        None,
        False,
    )
    assert stored["revision"] == 2
    assert stored["due_in"] <= timedelta(0)
    assert await calendar_sync.run_once(sessions, FakeCalendar()) == 1
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_concurrent_rounds_during_a_refusal_attempt_each_row_once(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    import asyncio

    bookings = [await new_booking() for _ in range(6)]
    calendar = FakeCalendar(outcome=REFUSED, delay=0.05)

    done = await asyncio.gather(*(calendar_sync.run_once(sessions, calendar) for _ in range(4)))

    assert sum(done) == len(bookings)
    assert sorted(calendar.calls) == sorted(("create", booking_id) for booking_id in bookings)
    for booking_id in bookings:
        stored = await row(engine, booking_id)
        assert (stored["state"], stored["attempts"], stored["leased"]) == ("pending", 0, False)


# --- Health --------------------------------------------------------------------------------


async def test_refused_credentials_degrade_health_although_nothing_is_due_or_failed(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    fresh_monitor: Monitor,
) -> None:  # noqa: ANN001
    await new_booking()
    assert status(True) == "ok"

    await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED))
    await measure(sessions, force=True)

    # By the counts alone all would be well: one pending row, waiting its turn.
    assert fresh_monitor.backlog == Backlog(pending=1, failed=0, oldest_due_seconds=0)
    assert fresh_monitor.credentials_rejected is True
    assert status(True) == "degraded"
    assert status(False) == "off"


async def test_only_a_success_clears_the_credentials_signal(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    fresh_monitor: Monitor,
) -> None:  # noqa: ANN001
    first, second = await new_booking(), await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED))
    assert status(True) == "degraded"

    # Rounds with nothing due, presence checks and counts say nothing about credentials.
    for _ in range(3):
        assert await calendar_sync.run_once(sessions, FakeCalendar()) == 0
        await calendar_sync.check_present(sessions, FakeCalendar(), force=True)
        await measure(sessions, force=True)
        fresh_monitor.heartbeat_at = time.monotonic()
    assert fresh_monitor.credentials_rejected is True
    assert status(True) == "degraded"

    # Nor does an ordinary failure: Google being unreachable is no proof either way.
    await execute(
        engine,
        "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s' WHERE booking_id = :id",
        id=first,
    )
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=TRANSIENT))
    assert fresh_monitor.credentials_rejected is True

    # One sync that Google accepted does.
    await execute(
        engine,
        "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s' WHERE booking_id = :id",
        id=second,
    )
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=SYNCED))
    await measure(sessions, force=True)
    assert fresh_monitor.credentials_rejected is False
    assert status(True) == "ok"


async def test_a_refusal_after_a_success_degrades_health_again(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:  # noqa: ANN001
    await new_booking()
    calendar = FakeCalendar(outcomes=[REFUSED, SYNCED])
    await calendar_sync.run_once(sessions, calendar)
    await make_due(engine)
    await calendar_sync.run_once(sessions, calendar)
    assert status(True) == "ok"

    await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED))
    assert status(True) == "degraded"


async def test_counts_and_the_oldest_due_age_are_unchanged_by_refused_rows(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    fresh_monitor: Monitor,
) -> None:  # noqa: ANN001
    refused = [await new_booking(), await new_booking()]
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED))
    waiting = await new_booking()
    await execute(
        engine,
        "UPDATE calendar_sync SET next_attempt_at = now() - interval '20 minutes'"
        " WHERE booking_id = :id",
        id=waiting,
    )

    await measure(sessions, force=True)

    backlog = fresh_monitor.backlog
    assert backlog is not None
    # All three are pending and none failed; only the row that is really due has an age.
    assert (backlog.pending, backlog.failed) == (3, 0)
    assert 20 * 60 - 5 <= backlog.oldest_due_seconds <= 20 * 60 + 60
    for booking_id in refused:
        assert (await row(engine, booking_id))["state"] == "pending"


async def test_a_failure_of_an_ended_booking_still_does_not_degrade_health(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    fresh_monitor: Monitor,
) -> None:  # noqa: ANN001
    """C1 holds: with the credentials fine, an old failure is not a health problem; with
    them refused, health is degraded for that reason alone."""
    booking_id = await new_booking()
    await execute(engine, "UPDATE calendar_sync SET state = 'failed', attempts = 8")
    await execute(
        engine,
        "UPDATE bookings SET start_at = now() - interval '3 hours',"
        " end_at = now() - interval '2 hours' WHERE id = :id",
        id=booking_id,
    )

    await measure(sessions, force=True)
    assert fresh_monitor.backlog == Backlog(pending=0, failed=0, oldest_due_seconds=0)
    assert status(True) == "ok"

    await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED))
    await measure(sessions, force=True)
    assert fresh_monitor.backlog == Backlog(pending=1, failed=0, oldest_due_seconds=0)
    assert status(True) == "degraded"


async def test_health_keeps_its_shape_and_says_only_the_word(
    client: AsyncClient,
    use_settings: SettingsSetter,
    tmp_path: Path,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
) -> None:
    client_json = tmp_path / "client.json"
    client_json.write_text(json.dumps({"installed": {"client_id": "c", "client_secret": "s"}}))
    use_settings(
        google_calendar_id="test@group.calendar.google.com",
        google_oauth_client_file=client_json,
        google_oauth_refresh_token="test-refresh-token",
    )
    await new_booking()
    assert (await client.get("/api/v1/health")).json() == {
        "status": "ok",
        "database": "ok",
        "calendar_sync": "ok",
    }

    await calendar_sync.run_once(sessions, FakeCalendar(outcome=REFUSED))

    degraded = await client.get("/api/v1/health")
    assert degraded.status_code == 200
    assert degraded.json() == {"status": "ok", "database": "ok", "calendar_sync": "degraded"}
    for private in ("invalid_grant", "token", "credential", "test-refresh-token"):
        assert private not in degraded.text


def test_a_restarted_process_does_not_know_about_an_earlier_refusal() -> None:
    """The signal lives in the process (no migration): a new one starts without it, and
    learns of the refusal at its own first attempt."""
    assert Monitor().credentials_rejected is False


# --- The real client and the engine together ------------------------------------------------


async def test_a_revoked_token_and_its_renewal_from_end_to_end(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,  # noqa: ANN001
    sync: GoogleCalendarSync,
    google: FakeGoogle,
) -> None:
    booking_id = await new_booking()

    # Revoked: every attempt is refused at the token endpoint, the calendar is never called.
    for _ in range(calendar_sync.MAX_ATTEMPTS + 1):
        google.reply(INVALID_GRANT)
        await make_due(engine)
        assert await calendar_sync.run_once(sessions, sync) == 1
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"]) == ("pending", 0)
    assert "invalid_grant" in str(stored["last_error"])
    assert is_longest_delay(stored["due_in"])
    assert {call.host for call in google.calls} == {"oauth2.googleapis.com"}
    assert status(True) == "degraded"

    # The token endpoint being unreachable instead is an ordinary failure: it is counted.
    google.reply(TimeoutError("timed out"))
    await make_due(engine)
    await calendar_sync.run_once(sessions, sync)
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"]) == ("pending", 1)
    assert status(True) == "degraded"  # no success yet

    # Reconnected: the refresh works, the event is created, health recovers.
    google.reply(TOKEN_OK, (200, event(booking_id)))
    await make_due(engine)
    assert await calendar_sync.run_once(sessions, sync) == 1
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == ("synced", 0, None)
    assert status(True) == "ok"
