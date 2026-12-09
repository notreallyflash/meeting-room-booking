"""scripts/calendar_sync_status.py: counts only, read-only, local databases only."""

import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import Employee
from tests.conftest import HEAD_REVISION, BookingFactory, EmployeeFactory, at

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import calendar_sync_status as status_script  # noqa: E402
from calendar_sync_status import EXIT_ATTENTION, EXIT_OK, EXIT_REFUSED, run  # noqa: E402

TITLE = "Confidential merger talk"
EMAIL = "layla.private@example.com"
NAME = "Layla Private"


class Lines(list[str]):
    def __call__(self, line: str) -> None:
        self.append(line)


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email=EMAIL, full_name=NAME)


@pytest.fixture
def sync_row(layla: Employee, make_booking: BookingFactory, engine: AsyncEngine):  # noqa: ANN201
    count = 0

    async def make(state: str, *, due_minutes_ago: int = 0, lease: str | None = None) -> uuid.UUID:
        nonlocal count
        count += 1
        booking = await make_booking(layla, at(9, day=count), at(10, day=count), title=TITLE)
        lease_at = {
            "held": "now() + interval '2 minutes'",
            "expired": "now() - interval '1 minute'",
        }
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO calendar_sync (booking_id, desired, state, attempts,"
                    " next_attempt_at, last_attempt_at, last_error, lease_token,"
                    " lease_expires_at) VALUES (:id, 'present', :state, :attempts,"
                    " now() - make_interval(mins => :ago), now() - interval '3 minutes',"
                    " :error, "
                    + ("gen_random_uuid(), " + lease_at[lease] if lease else "NULL, NULL")
                    + ")"
                ),
                {
                    "id": booking.id,
                    "state": state,
                    "attempts": 2 if state == "failed" else 0,
                    "ago": due_minutes_ago,
                    "error": "503 backendError" if state == "failed" else None,
                },
            )
        return booking.id

    return make


async def test_all_quiet(engine: AsyncEngine, sync_row) -> None:  # noqa: ANN001
    await sync_row("synced")
    await sync_row("pending", due_minutes_ago=-5)  # in backoff
    out = Lines()

    assert await run(engine, out=out) == EXIT_OK

    assert out == [
        f"calendar sync at revision {HEAD_REVISION}",
        "  pending  1 (due now 0, in backoff 1, failed before 0)",
        "  synced   1",
        "  failed   0",
        "  in progress 0, expired leases 0",
        "  oldest due work waiting: none",
        "  last successful attempt: 3m ago",
        "OK  nothing needs attention",
    ]


async def test_what_needs_attention_is_named_without_any_ids(engine: AsyncEngine, sync_row) -> None:  # noqa: ANN001
    ids = [
        await sync_row("failed"),
        await sync_row("pending", due_minutes_ago=40),
        await sync_row("pending", lease="expired"),
        await sync_row("pending", lease="held"),
    ]
    out = Lines()

    assert await run(engine, out=out) == EXIT_ATTENTION

    assert out[-3:] == [
        "ATTENTION  1 failed (scripts/calendar_sync_retry.py --all-failed)",
        "ATTENTION  due work has waited over 15 minutes (is a worker running?)",
        "ATTENTION  1 expired lease(s) (a process stopped mid-attempt)",
    ]
    assert "  in progress 1, expired leases 1" in out
    assert "  oldest due work waiting: 40m" in out
    text_out = "\n".join(out)
    for private in (*map(str, ids), TITLE, EMAIL, NAME, "backendError"):
        assert private not in text_out


async def test_it_writes_nothing(engine: AsyncEngine, sync_row) -> None:  # noqa: ANN001
    await sync_row("failed")
    await sync_row("pending", lease="expired")
    query = "SELECT c::text, xmin::text FROM calendar_sync c ORDER BY booking_id"
    async with engine.connect() as conn:
        before = (await conn.execute(text(query))).all()

    await run(engine, out=Lines())

    async with engine.connect() as conn:
        assert (await conn.execute(text(query))).all() == before


async def test_an_unknown_revision_is_refused(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(status_script, "KNOWN_REVISIONS", ("0009",))
    out = Lines()
    assert await run(engine, out=out) == EXIT_REFUSED
    assert out == [f"STOP  Alembic revision is {HEAD_REVISION}, not one of 0009. Nothing was read."]


def test_it_shares_the_retry_scripts_target_rules() -> None:
    import calendar_sync_retry

    assert status_script.check_target_url is calendar_sync_retry.check_target_url
