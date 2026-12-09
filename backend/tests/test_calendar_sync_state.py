"""Stored Google Calendar sync state (design G1.5): leases, retries, recovery.

Google is always a fake here. The database is the real test database, because the
guarantees under test (one attempt per row across processes, recovery after a crash)
come from PostgreSQL itself: row locks, SKIP LOCKED and lease expiry.
"""

import asyncio
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import calendar_sync
from app.google_calendar import EventDetails, Outcome
from app.models import Booking, Employee
from tests.conftest import BookingFactory, EmployeeFactory, at

BACKEND_DIR = Path(__file__).resolve().parents[1]
SYNCED = Outcome(ok=True)
TRANSIENT = Outcome(ok=False, reason="creating the event answered 503 backendError")
PERMANENT = Outcome(ok=False, permanent=True, reason="the event id is taken")


@dataclass
class FakeCalendar:
    """Answers with `outcomes` in turn (then `outcome`), after `delay` seconds."""

    enabled = True
    outcome: Outcome = SYNCED
    outcomes: list[Outcome] = field(default_factory=list)
    delay: float = 0.0
    error: Exception | None = None
    calls: list[tuple[str, uuid.UUID]] = field(default_factory=list)

    async def _answer(self, action: str, booking_id: uuid.UUID) -> Outcome:
        self.calls.append((action, booking_id))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.outcomes.pop(0) if self.outcomes else self.outcome

    async def ensure_event(self, details: EventDetails) -> Outcome:
        return await self._answer("create", details.booking_id)

    async def remove_event(self, booking_id: uuid.UUID) -> Outcome:
        return await self._answer("delete", booking_id)


@pytest.fixture
def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee()


@pytest.fixture
def new_booking(
    layla: Employee, make_booking: BookingFactory, sessions: async_sessionmaker[AsyncSession]
):  # noqa: ANN201
    """A confirmed booking with its sync row, as POST /bookings leaves it (pending)."""
    count = 0

    async def make() -> uuid.UUID:
        nonlocal count
        count += 1
        booking = await make_booking(layla, at(9, day=count), at(10, day=count))
        async with sessions() as db:
            await calendar_sync.mark_present(db, booking.id)
            await db.commit()
        return booking.id

    return make


async def row(engine: AsyncEngine, booking_id: uuid.UUID) -> dict[str, object]:
    async with engine.connect() as connection:
        found = (
            await connection.execute(
                text(
                    "SELECT desired, state, revision, attempts, last_error,"
                    " lease_token IS NOT NULL AS leased,"
                    " next_attempt_at - now() AS due_in"
                    " FROM calendar_sync WHERE booking_id = :id"
                ),
                {"id": booking_id},
            )
        ).one()
    return dict(found._mapping)


async def execute(engine: AsyncEngine, sql: str, **params: object) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(sql), params)


async def make_due(engine: AsyncEngine) -> None:
    """Skip the backoff wait: every pending row is due now."""
    await execute(engine, "UPDATE calendar_sync SET next_attempt_at = now() - interval '1 s'")


# --- The happy path and outcomes --------------------------------------------------------


async def test_a_worker_round_creates_due_events_and_marks_them_synced(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    first, second = await new_booking(), await new_booking()
    calendar = FakeCalendar()

    assert await calendar_sync.run_once(sessions, calendar) == 2

    assert sorted(calendar.calls) == sorted([("create", first), ("create", second)])
    for booking_id in (first, second):
        assert (await row(engine, booking_id))["state"] == "synced"
        assert not (await row(engine, booking_id))["leased"]
    assert await calendar_sync.run_once(sessions, calendar) == 0  # nothing left


async def test_a_transient_failure_is_retried_later_with_growing_delays(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    calendar = FakeCalendar(outcome=TRANSIENT)

    await calendar_sync.run_once(sessions, calendar)
    first = await row(engine, booking_id)
    assert (first["state"], first["attempts"], first["last_error"]) == (
        "pending",
        1,
        TRANSIENT.reason,
    )
    assert timedelta(seconds=26) < first["due_in"] < timedelta(seconds=34)  # 30 s +-10%
    assert await calendar_sync.run_once(sessions, calendar) == 0  # not due yet

    await make_due(engine)
    await calendar_sync.run_once(sessions, calendar)
    second = await row(engine, booking_id)
    assert second["attempts"] == 2
    assert timedelta(seconds=53) < second["due_in"] < timedelta(seconds=67)  # 60 s +-10%


async def test_retries_stop_after_the_maximum_attempts(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    calendar = FakeCalendar(outcome=TRANSIENT)

    for _ in range(calendar_sync.MAX_ATTEMPTS):
        assert await calendar_sync.run_once(sessions, calendar) == 1
        await make_due(engine)

    assert (await row(engine, booking_id))["state"] == "failed"
    assert (await row(engine, booking_id))["attempts"] == calendar_sync.MAX_ATTEMPTS
    assert await calendar_sync.run_once(sessions, calendar) == 0  # failed rows wait for a person
    assert len(calendar.calls) == calendar_sync.MAX_ATTEMPTS


async def test_a_permanent_failure_stops_at_once(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()

    await calendar_sync.run_once(sessions, FakeCalendar(outcome=PERMANENT))

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == (
        "failed",
        1,
        PERMANENT.reason,
    )


async def test_a_retry_after_failure_succeeds_and_clears_the_error(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    calendar = FakeCalendar(outcomes=[TRANSIENT])

    await calendar_sync.run_once(sessions, calendar)
    await make_due(engine)
    await calendar_sync.run_once(sessions, calendar)

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == ("synced", 0, None)


async def test_a_bug_in_the_calendar_code_becomes_a_retryable_failure(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()

    await calendar_sync.run_once(sessions, FakeCalendar(error=RuntimeError("bug")))

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["leased"], stored["last_error"]) == (
        "pending",
        False,
        "RuntimeError",
    )


async def test_a_manual_retry_restarts_a_failed_row(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking, db: AsyncSession
) -> None:
    booking_id = await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=PERMANENT))
    booking = await db.get(Booking, booking_id)
    assert booking is not None

    await calendar_sync.requeue(db, booking)

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == ("pending", 0, None)
    # Same wish (present), but a manual retry is a new request: a new revision, so an
    # attempt that may still be running cannot overwrite this fresh start.
    assert stored["revision"] == 2
    assert await calendar_sync.run_once(sessions, FakeCalendar()) == 1
    assert (await row(engine, booking_id))["state"] == "synced"


# --- Leases: one attempt per row, across workers and processes ----------------------------


async def test_concurrent_workers_never_attempt_the_same_row(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    """Five workers (each with its own connections) race over twelve due rows: every row
    is attempted exactly once."""
    bookings = [await new_booking() for _ in range(12)]
    calendar = FakeCalendar(delay=0.05)

    async def drain_worker() -> None:
        while await calendar_sync.run_once(sessions, calendar, limit=2):
            pass

    await asyncio.gather(*(drain_worker() for _ in range(5)))

    attempted = Counter(booking_id for _, booking_id in calendar.calls)
    assert attempted == Counter(bookings)  # each once, none missed
    for booking_id in bookings:
        assert (await row(engine, booking_id))["state"] == "synced"


async def test_separate_os_processes_never_attempt_the_same_row(
    engine: AsyncEngine, new_booking, tmp_path: Path, test_database_url: str
) -> None:
    """The same, with real separate processes: no shared memory, only PostgreSQL."""
    bookings = [await new_booking() for _ in range(16)]
    start_at = time.time() + 6  # every process ready before the race starts
    outputs = [tmp_path / f"process-{n}.txt" for n in range(4)]
    env = os.environ | {"SYNC_TEST_DATABASE_URL": test_database_url}
    processes = [
        subprocess.Popen(
            [sys.executable, "-m", "tests.sync_worker_process", str(output), str(start_at)],
            cwd=BACKEND_DIR,
            env=env,
        )
        for output in outputs
    ]
    for process in processes:
        assert await asyncio.to_thread(process.wait, 60) == 0

    handled = [uuid.UUID(line) for output in outputs for line in output.read_text().split()]
    assert Counter(handled) == Counter(bookings)  # each exactly once across processes
    assert sum(1 for output in outputs if output.read_text().strip()) >= 2  # a real race
    for booking_id in bookings:
        assert (await row(engine, booking_id))["state"] == "synced"


async def test_a_leased_row_cannot_be_claimed_again(
    sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()

    held = await calendar_sync.claim_one(sessions, booking_id)

    assert held is not None
    assert await calendar_sync.claim_one(sessions, booking_id) is None
    assert await calendar_sync.claim_due(sessions, 10) == []


async def test_a_process_whose_lease_was_taken_over_writes_nothing(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    """A stalled process comes back after its lease expired and another took over."""
    booking_id = await new_booking()
    stalled = await calendar_sync.claim_one(sessions, booking_id)
    assert stalled is not None
    await execute(engine, "UPDATE calendar_sync SET lease_expires_at = now() - interval '1 s'")
    successor = await calendar_sync.claim_one(sessions, booking_id)
    assert successor is not None

    assert await calendar_sync.record(sessions, stalled, PERMANENT) == "pending"
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["leased"]) == ("pending", 0, True)

    assert await calendar_sync.record(sessions, successor, SYNCED) == "synced"
    assert (await row(engine, booking_id))["state"] == "synced"


# --- Recovery after a restart ------------------------------------------------------------


async def test_a_crash_mid_attempt_is_recovered_once_the_lease_expires(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    """A process claimed the row and stopped (no outcome ever written)."""
    booking_id = await new_booking()
    assert await calendar_sync.claim_one(sessions, booking_id) is not None  # then "crashes"
    calendar = FakeCalendar()

    assert await calendar_sync.run_once(sessions, calendar) == 0  # lease still valid

    await execute(engine, "UPDATE calendar_sync SET lease_expires_at = now() - interval '1 s'")
    assert await calendar_sync.run_once(sessions, calendar) == 1  # after a restart
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_a_crash_after_commit_before_any_attempt_is_picked_up(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    """The booking and its pending row were committed; the process died before the
    immediate attempt. A fresh worker (a restarted process) finds it."""
    booking_id = await new_booking()

    assert await calendar_sync.run_once(sessions, FakeCalendar()) == 1
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_the_worker_loop_runs_rounds_until_stopped(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(calendar_sync, "POLL_SECONDS", 0.05)
    first = await new_booking()
    worker = asyncio.create_task(calendar_sync.worker(sessions, FakeCalendar()))
    try:
        for _ in range(100):
            if (await row(engine, first))["state"] == "synced":
                break
            await asyncio.sleep(0.05)
        second = await new_booking()  # arrives while the worker is idle
        for _ in range(100):
            if (await row(engine, second))["state"] == "synced":
                break
            await asyncio.sleep(0.05)
        assert (await row(engine, second))["state"] == "synced"
    finally:
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker


# --- Revisions: a cancellation during a create -----------------------------------------


async def test_a_cancellation_during_a_create_is_not_lost(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    claim = await calendar_sync.claim_one(sessions, booking_id)  # the create starts
    assert claim is not None and claim.desired == "present"

    async with sessions() as db:  # the booking is cancelled meanwhile
        await calendar_sync.mark_absent(db, booking_id)
        await db.commit()
    # The create finishes: its success is for the old wish.
    assert await calendar_sync.record(sessions, claim, SYNCED) == "pending"

    stored = await row(engine, booking_id)
    assert (stored["desired"], stored["state"], stored["revision"]) == ("absent", "pending", 2)
    calendar = FakeCalendar()
    assert await calendar_sync.run_once(sessions, calendar) == 1  # due at once
    assert calendar.calls == [("delete", booking_id)]
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_asking_for_the_same_thing_again_does_not_bump_the_revision(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    async with sessions() as db:
        await calendar_sync.mark_absent(db, booking_id)
        await calendar_sync.mark_absent(db, booking_id)
        await db.commit()

    assert (await row(engine, booking_id))["revision"] == 2


# --- On the request path -------------------------------------------------------------------


async def test_a_slow_attempt_answers_pending_and_finishes_in_the_background(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(calendar_sync, "INLINE_WAIT_SECONDS", 0.05)
    booking_id = await new_booking()

    shown = await calendar_sync.sync_now(sessions, FakeCalendar(delay=0.5), booking_id)

    assert shown == "pending"
    assert (await row(engine, booking_id))["leased"]  # still its attempt, not up for grabs
    await calendar_sync.drain()
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["leased"]) == ("synced", False)


async def test_sync_now_defers_to_whoever_holds_the_lease(
    sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    assert await calendar_sync.claim_one(sessions, booking_id) is not None
    calendar = FakeCalendar()

    assert await calendar_sync.sync_now(sessions, calendar, booking_id) == "pending"
    assert calendar.calls == []


# --- Manual retries racing with running attempts (F5) ----------------------------------


async def retry(sessions: async_sessionmaker[AsyncSession], booking_id: uuid.UUID) -> None:
    """What POST /bookings/{id}/calendar-sync stores before its own attempt."""
    async with sessions() as db:
        booking = await db.get(Booking, booking_id)
        assert booking is not None
        await calendar_sync.requeue(db, booking)


@pytest.mark.parametrize(
    "late", [TRANSIENT, PERMANENT, SYNCED], ids=["transient", "permanent", "success"]
)
async def test_a_retry_during_an_attempt_is_not_overwritten_by_that_attempt(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking, late: Outcome
) -> None:
    """The attempt started before the retry; whatever it reports, the retry's fresh
    start (attempts 0, no error, due now) stands, and the retry gets its own attempt."""
    booking_id = await new_booking()
    await execute(engine, "UPDATE calendar_sync SET attempts = 5, last_error = 'earlier'")
    running = await calendar_sync.claim_one(sessions, booking_id)
    assert running is not None
    await retry(sessions, booking_id)  # the owner presses "Try again" meanwhile

    assert await calendar_sync.record(sessions, running, late) == "pending"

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


async def test_two_quick_retries_run_one_attempt_at_a_time_and_the_last_one_counts(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=PERMANENT))
    assert (await row(engine, booking_id))["state"] == "failed"
    calendar = FakeCalendar(delay=0.3, outcome=TRANSIENT)

    await retry(sessions, booking_id)
    first = asyncio.create_task(calendar_sync.sync_now(sessions, calendar, booking_id))
    await asyncio.sleep(0.1)  # the first retry's attempt is now running
    await retry(sessions, booking_id)
    assert await calendar_sync.sync_now(sessions, calendar, booking_id) == "pending"
    assert await first == "pending"  # its failure belongs to the superseded retry

    assert len(calendar.calls) == 1  # never two attempts at once
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["revision"]) == ("pending", 0, 3)
    assert await calendar_sync.run_once(sessions, FakeCalendar()) == 1
    assert (await row(engine, booking_id))["state"] == "synced"


async def test_a_retry_after_a_transient_failure_does_not_wait_out_the_backoff(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    await calendar_sync.run_once(sessions, FakeCalendar(outcome=TRANSIENT))
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"]) == ("pending", 1)
    assert stored["due_in"] > timedelta(seconds=20)  # waiting out its backoff

    await retry(sessions, booking_id)
    calendar = FakeCalendar()
    assert await calendar_sync.sync_now(sessions, calendar, booking_id) == "synced"

    assert calendar.calls == [("create", booking_id)]
    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == ("synced", 0, None)


async def test_a_stalled_attempt_returning_after_a_retry_took_over_writes_nothing(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    booking_id = await new_booking()
    stalled = await calendar_sync.claim_one(sessions, booking_id)
    assert stalled is not None
    await execute(engine, "UPDATE calendar_sync SET lease_expires_at = now() - interval '1 s'")

    await retry(sessions, booking_id)
    assert await calendar_sync.sync_now(sessions, FakeCalendar(), booking_id) == "synced"
    assert await calendar_sync.record(sessions, stalled, PERMANENT) == "pending"

    stored = await row(engine, booking_id)
    assert (stored["state"], stored["attempts"], stored["last_error"]) == ("synced", 0, None)


# --- Waking the worker (F4) ---------------------------------------------------------------


async def wait_for_state(engine: AsyncEngine, booking_id: uuid.UUID, state: str) -> None:
    for _ in range(250):  # up to 5 s; a poll would take a minute here
        if (await row(engine, booking_id))["state"] == state:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"still not {state}: {await row(engine, booking_id)}")


async def test_a_cancel_during_a_slow_create_is_deleted_without_waiting_for_a_poll(
    engine: AsyncEngine,
    sessions: async_sessionmaker[AsyncSession],
    new_booking,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The request path as POST then DELETE /bookings use it: the create is still
    running when the cancellation arrives, so the cancel answers "pending"; when the
    create finishes, the delete starts at once in this process, not a poll later."""
    monkeypatch.setattr(calendar_sync, "POLL_SECONDS", 60)
    monkeypatch.setattr(calendar_sync, "INLINE_WAIT_SECONDS", 0.05)
    calendar = FakeCalendar(delay=0.3)
    worker = asyncio.create_task(calendar_sync.worker(sessions, calendar))
    try:
        await asyncio.sleep(0.2)  # its first round found nothing; it now waits a minute
        booking_id = await new_booking()
        assert await calendar_sync.sync_now(sessions, calendar, booking_id) == "pending"
        async with sessions() as db:
            await calendar_sync.mark_absent(db, booking_id)
            await db.commit()
        assert await calendar_sync.sync_now(sessions, calendar, booking_id) == "pending"

        await wait_for_state(engine, booking_id, "synced")

        assert calendar.calls == [("create", booking_id), ("delete", booking_id)]
        stored = await row(engine, booking_id)
        assert (stored["desired"], stored["revision"]) == ("absent", 2)
    finally:
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker
        await calendar_sync.drain()
    assert calendar_sync._wakers == set()  # a stopped worker is woken no more


async def test_a_wake_is_only_a_hint_and_polling_still_finds_the_work(
    engine: AsyncEngine, sessions: async_sessionmaker[AsyncSession], new_booking
) -> None:
    """With no worker in this process (as in another process), nothing is woken, and
    the superseded row is still due for any process's next poll."""
    assert calendar_sync._wakers == set()
    booking_id = await new_booking()
    running = await calendar_sync.claim_one(sessions, booking_id)
    assert running is not None
    async with sessions() as db:
        await calendar_sync.mark_absent(db, booking_id)
        await db.commit()

    assert await calendar_sync.record(sessions, running, SYNCED) == "pending"  # wakes no one

    calendar = FakeCalendar()
    assert await calendar_sync.run_once(sessions, calendar) == 1
    assert calendar.calls == [("delete", booking_id)]


def test_backoff_grows_is_capped_and_jittered() -> None:
    for failures, base in [(1, 30), (2, 60), (3, 120), (7, 1800), (20, 1800)]:
        values = {calendar_sync.backoff_seconds(failures) for _ in range(50)}
        assert all(0.9 * base <= value <= 1.1 * base for value in values)
        assert len(values) > 1  # jittered
