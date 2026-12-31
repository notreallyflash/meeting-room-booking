"""Worker monitoring (design G1.5, cycle 4): heartbeat, cached backlog, one public word.

Google is always a fake here; the database is the test database.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import calendar_sync
from app.calendar_sync import Backlog, Monitor, measure, report, status
from app.models import Employee
from tests.conftest import BookingFactory, EmployeeFactory, SettingsSetter, at
from tests.test_calendar_sync_state import FakeCalendar

TITLE = "Confidential merger talk"
EMAIL = "layla.private@example.com"


@pytest.fixture(autouse=True)
def fresh_monitor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Monitor]:
    """Each test starts from a process that has not run a worker yet."""
    fresh = Monitor()
    monkeypatch.setattr(calendar_sync, "monitor", fresh)
    yield fresh


@pytest.fixture
def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email=EMAIL, full_name="Layla Private")


@pytest.fixture
def sync_row(layla: Employee, make_booking: BookingFactory, engine: AsyncEngine):  # noqa: ANN201
    count = 0

    async def make(state: str, *, due_minutes_ago: int = 0, ended: bool = False) -> uuid.UUID:
        nonlocal count
        count += 1
        booking = await make_booking(layla, at(9, day=count), at(10, day=count), title=TITLE)
        async with engine.begin() as conn:
            if ended:  # an hour long, over at least an hour ago (each in its own slot)
                await conn.execute(
                    text(
                        "UPDATE bookings SET start_at = now() - make_interval(hours => :h + 1),"
                        " end_at = now() - make_interval(hours => :h) WHERE id = :id"
                    ),
                    {"id": booking.id, "h": 2 * count},
                )
            await conn.execute(
                text(
                    "INSERT INTO calendar_sync (booking_id, desired, state, next_attempt_at,"
                    " last_error) VALUES (:id, 'present', :state,"
                    " now() - make_interval(mins => :ago), :error)"
                ),
                {
                    "id": booking.id,
                    "state": state,
                    "ago": due_minutes_ago,
                    "error": "503 backendError" if state == "failed" else None,
                },
            )
        return booking.id

    return make


def healthy(monitor: Monitor) -> Monitor:
    monitor.running = True
    monitor.heartbeat_at = time.monotonic()
    monitor.backlog = Backlog(pending=0, failed=0, oldest_due_seconds=0)
    return monitor


# --- The one public word ---------------------------------------------------------------------


def test_off_when_sync_is_not_configured(fresh_monitor: Monitor) -> None:
    healthy(fresh_monitor)
    assert status(False) == "off"


def test_ok_while_the_worker_runs_rounds_and_nothing_is_stuck(fresh_monitor: Monitor) -> None:
    assert status(True) == "degraded"  # configured, but no worker in this process
    healthy(fresh_monitor)
    assert status(True) == "ok"
    fresh_monitor.backlog = None  # not counted yet: the worker's first minute
    assert status(True) == "ok"


@pytest.mark.parametrize(
    "problem",
    [
        "stopped",
        "stalled",
        "round_failed",
        "count_failed",
        "a_sync_failed",
        "due_work_waiting",
    ],
)
def test_degraded_for_each_problem(fresh_monitor: Monitor, problem: str) -> None:
    monitor = healthy(fresh_monitor)
    stale = time.monotonic() - calendar_sync.HEARTBEAT_STALE_SECONDS - 1
    limit = calendar_sync.OLDEST_DUE_LIMIT_SECONDS
    {
        "stopped": lambda: setattr(monitor, "running", False),
        "stalled": lambda: setattr(monitor, "heartbeat_at", stale),
        "round_failed": lambda: setattr(monitor, "last_round_failed", True),
        "count_failed": lambda: setattr(monitor, "measure_failed", True),
        "a_sync_failed": lambda: setattr(monitor, "backlog", Backlog(0, 1, 0)),
        "due_work_waiting": lambda: setattr(monitor, "backlog", Backlog(3, 0, limit + 1)),
    }[problem]()
    assert status(True) == "degraded"


def test_pending_work_within_its_time_is_not_a_problem(fresh_monitor: Monitor) -> None:
    healthy(fresh_monitor).backlog = Backlog(
        pending=40, failed=0, oldest_due_seconds=calendar_sync.OLDEST_DUE_LIMIT_SECONDS
    )
    assert status(True) == "ok"


async def test_health_shows_only_the_word_and_does_no_extra_database_work(
    client: AsyncClient,
    use_settings: SettingsSetter,
    tmp_path: Path,
    fresh_monitor: Monitor,
    sync_row,  # noqa: ANN001
    engine: AsyncEngine,
) -> None:
    await sync_row("failed")
    client_file = tmp_path / "client.json"
    client_file.write_text(json.dumps({"installed": {"client_id": "c", "client_secret": "s"}}))
    use_settings(
        google_calendar_id="test@group.calendar.google.com",
        google_oauth_client_file=client_file,
        google_oauth_refresh_token="test-refresh-token",
    )
    healthy(fresh_monitor)

    statements: list[str] = []

    def seen(conn, cursor, statement, *args) -> None:  # noqa: ANN001
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", seen)
    try:
        ok = await client.get("/api/v1/health")
        fresh_monitor.backlog = Backlog(pending=0, failed=1, oldest_due_seconds=0)
        degraded = await client.get("/api/v1/health")
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", seen)

    assert ok.json() == {"status": "ok", "database": "ok", "calendar_sync": "ok"}
    assert degraded.json() == {"status": "ok", "database": "ok", "calendar_sync": "degraded"}
    # Only the existing reachability check: the word itself costs no query.
    assert not [s for s in statements if "calendar_sync" in s]
    for private in (TITLE, EMAIL, "backendError", "test-refresh-token", "pending", "failed"):
        assert private not in degraded.text


async def test_liveness_is_unchanged_and_database_free(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/live")
    assert response.json() == {"status": "ok"}


# --- The backlog count -----------------------------------------------------------------------


async def test_measure_counts_pending_failed_and_the_oldest_due_work(
    sessions: async_sessionmaker[AsyncSession], sync_row, fresh_monitor: Monitor
) -> None:  # noqa: ANN001
    await sync_row("pending", due_minutes_ago=20)
    await sync_row("pending", due_minutes_ago=-5)  # in backoff: not yet due, not waiting
    await sync_row("failed")
    await sync_row("synced")

    await measure(sessions)

    backlog = fresh_monitor.backlog
    assert backlog is not None
    assert (backlog.pending, backlog.failed) == (2, 1)
    assert 20 * 60 - 5 <= backlog.oldest_due_seconds <= 20 * 60 + 60
    assert status(True) == "degraded"  # not running here, and one failed


async def test_a_failure_of_an_ended_booking_no_longer_degrades_health(
    sessions: async_sessionmaker[AsyncSession], sync_row, fresh_monitor: Monitor
) -> None:  # noqa: ANN001
    healthy(fresh_monitor)
    await sync_row("failed", ended=True)
    await sync_row("synced")

    await measure(sessions, force=True)

    assert fresh_monitor.backlog == Backlog(pending=0, failed=0, oldest_due_seconds=0)
    assert status(True) == "ok"


async def test_a_failure_of_a_booking_that_has_not_ended_still_degrades_health(
    sessions: async_sessionmaker[AsyncSession],
    sync_row,
    fresh_monitor: Monitor,
    engine: AsyncEngine,
) -> None:  # noqa: ANN001
    healthy(fresh_monitor)
    await sync_row("failed", ended=True)
    upcoming = await sync_row("failed")

    await measure(sessions, force=True)
    assert fresh_monitor.backlog is not None
    assert fresh_monitor.backlog.failed == 1
    assert status(True) == "degraded"

    # A booking under way has not ended either: its failure still counts.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE bookings SET start_at = now() - interval '10 minutes',"
                " end_at = now() + interval '10 minutes' WHERE id = :id"
            ),
            {"id": upcoming},
        )
    await measure(sessions, force=True)
    assert fresh_monitor.backlog.failed == 1
    assert status(True) == "degraded"

    # And once it is over, health recovers by itself at the next count.
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE bookings SET start_at = now() - interval '30 minutes',"
                " end_at = now() - interval '1 second' WHERE id = :id"
            ),
            {"id": upcoming},
        )
    await measure(sessions, force=True)
    assert fresh_monitor.backlog.failed == 0
    assert status(True) == "ok"


async def test_ended_bookings_change_only_the_failed_count(
    sessions: async_sessionmaker[AsyncSession], sync_row, fresh_monitor: Monitor
) -> None:  # noqa: ANN001
    # Pending work is counted, and its waiting measured, whether or not the booking has
    # ended: an event still to be removed or created is still work the worker owes.
    await sync_row("pending", due_minutes_ago=20, ended=True)
    await sync_row("pending", due_minutes_ago=5)
    await sync_row("pending", due_minutes_ago=-5, ended=True)
    await sync_row("failed", ended=True)
    await sync_row("failed", ended=True)
    await sync_row("failed")
    await sync_row("failed")
    await sync_row("failed")
    await sync_row("synced", ended=True)
    await sync_row("synced")

    await measure(sessions, force=True)

    backlog = fresh_monitor.backlog
    assert backlog is not None
    assert (backlog.pending, backlog.failed) == (3, 3)
    assert 20 * 60 - 5 <= backlog.oldest_due_seconds <= 20 * 60 + 60


async def test_measure_runs_at_most_once_a_minute(
    sessions: async_sessionmaker[AsyncSession], sync_row, fresh_monitor: Monitor
) -> None:  # noqa: ANN001
    await measure(sessions)
    assert fresh_monitor.backlog == Backlog(0, 0, 0)
    await sync_row("failed")

    await measure(sessions)  # within the minute: the cached count stands
    assert fresh_monitor.backlog == Backlog(0, 0, 0)

    await measure(sessions, force=True)
    assert fresh_monitor.backlog == Backlog(0, 1, 0)


async def test_a_failing_count_is_reported_not_raised(fresh_monitor: Monitor) -> None:
    def broken() -> object:
        raise ConnectionError("database asleep")

    await measure(broken)  # type: ignore[arg-type]
    assert fresh_monitor.measure_failed
    healthy(fresh_monitor)
    fresh_monitor.measure_failed = True
    assert status(True) == "degraded"


# --- The operator's log line -------------------------------------------------------------------


def test_the_log_line_has_counts_only_and_comes_every_five_minutes(
    fresh_monitor: Monitor, caplog: pytest.LogCaptureFixture
) -> None:
    healthy(fresh_monitor).backlog = Backlog(pending=3, failed=0, oldest_due_seconds=42.7)
    fresh_monitor.last_success_at = time.monotonic() - 9
    caplog.set_level(logging.INFO, logger="uvicorn.error")

    report()
    report()  # within five minutes: nothing more

    lines = [r.getMessage() for r in caplog.records if "Google Calendar sync:" in r.getMessage()]
    assert len(lines) == 1
    assert lines[0].startswith("Google Calendar sync: ok pending=3 failed=0 oldest_due=42s")
    assert lines[0].endswith(("last_success=9s", "last_success=10s"))


# --- The worker keeps it all up to date --------------------------------------------------------


async def test_the_worker_beats_counts_and_records_successes(
    sessions: async_sessionmaker[AsyncSession],
    sync_row,  # noqa: ANN001
    fresh_monitor: Monitor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await sync_row("pending", due_minutes_ago=1)
    monkeypatch.setattr(calendar_sync, "POLL_SECONDS", 0.05)
    task = asyncio.create_task(calendar_sync.worker(sessions, FakeCalendar()))
    try:
        for _ in range(100):
            if fresh_monitor.last_success_at is not None and fresh_monitor.backlog is not None:
                break
            await asyncio.sleep(0.05)
        assert fresh_monitor.running
        assert fresh_monitor.heartbeat_at is not None
        assert fresh_monitor.last_success_at is not None
        assert fresh_monitor.backlog is not None
        assert status(True) == "ok"
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not fresh_monitor.running
    assert status(True) == "degraded"
