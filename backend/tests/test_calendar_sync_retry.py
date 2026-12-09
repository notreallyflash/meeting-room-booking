"""scripts/calendar_sync_retry.py: requeue failed syncs only, dry run by default, no Google.

On the test database only. The worker is never involved: the script talks to nobody
but PostgreSQL.
"""

import asyncio
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app import calendar_sync
from app.models import Employee
from tests.conftest import HEAD_REVISION, BookingFactory, EmployeeFactory, at
from tests.test_calendar_sync_state import FakeCalendar

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import calendar_sync_retry as retry  # noqa: E402
from calendar_sync_retry import (  # noqa: E402
    EXIT_ERROR,
    EXIT_NOTHING,
    EXIT_OK,
    EXIT_REFUSED,
    MAX_ROWS,
    Refused,
    Selection,
    check_target_url,
    run,
)

SECRET = "pw-marker-5c1e"  # must never appear in any message
TITLE = "Confidential merger talk"
EMAIL = "layla.private@example.com"
NAME = "Layla Private"
ERROR = "creating the event answered 503 backendError"
ROW = (
    "SELECT state, revision, attempts, desired, last_error, lease_token IS NULL,"
    " next_attempt_at <= now(), updated_at FROM calendar_sync WHERE booking_id = :id"
)


class Lines(list[str]):
    def __call__(self, line: str) -> None:
        self.append(line)

    @property
    def text(self) -> str:
        return "\n".join(self)


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email=EMAIL, full_name=NAME)


@pytest.fixture
def booking_with_sync(layla: Employee, make_booking: BookingFactory, engine: AsyncEngine):  # noqa: ANN201
    """A booking (with a private title) and its calendar_sync row in the given state."""
    count = 0

    async def make(
        state: str = "failed",
        *,
        revision: int = 1,
        attempts: int = 8,
        last_attempt_minutes_ago: int = 10,
        leased: bool = False,
    ) -> uuid.UUID:
        nonlocal count
        count += 1
        booking = await make_booking(layla, at(9, day=count), at(10, day=count), title=TITLE)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO calendar_sync (booking_id, desired, state, revision, attempts,"
                    " next_attempt_at, last_attempt_at, last_error, lease_token,"
                    " lease_expires_at)"
                    " VALUES (:id, 'present', :state, :revision, :attempts,"
                    " now() + interval '1 day', now() - make_interval(mins => :ago), :error,"
                    " CASE WHEN :leased THEN gen_random_uuid() END,"
                    " CASE WHEN :leased THEN now() + interval '3 minutes' END)"
                ),
                {
                    "id": booking.id,
                    "state": state,
                    "revision": revision,
                    "attempts": attempts,
                    "ago": last_attempt_minutes_ago,
                    "error": ERROR if state == "failed" else None,
                    "leased": leased,
                },
            )
        return booking.id

    return make


async def row(engine: AsyncEngine, booking_id: uuid.UUID) -> tuple:
    async with engine.connect() as conn:
        return tuple((await conn.execute(text(ROW), {"id": booking_id})).one())


async def all_rows(engine: AsyncEngine) -> list[tuple]:
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT c::text FROM calendar_sync c ORDER BY booking_id"))
        return [tuple(r) for r in result]


# --- Target checks (before connecting) -----------------------------------------------------


@pytest.mark.parametrize(
    ("url", "rule"),
    [
        ("postgresql://u:pw@127.0.0.1:5434/db", "postgresql+asyncpg"),
        ("postgresql+asyncpg://u:pw@127.0.0.1/db", "name its port"),
        ("postgresql+asyncpg://u:pw@127.0.0.1:5432/db", "port 5432 is never used"),
        ("postgresql+asyncpg://u:pw@localhost:5432/db", "port 5432 is never used"),
        ("postgresql+asyncpg://u:pw@ep-x.neon.tech:5432/db", "port 5432 is never used"),
        ("postgresql+asyncpg://u:pw@ep-x.neon.tech:5434/db", "loopback"),
        ("postgresql+asyncpg://u:pw@10.0.0.5:5434/db", "loopback"),
        ("postgresql+asyncpg://u:pw@127.0.0.1:5434/db?host=db.example.com", "override"),
        ("not a url", "not a valid URL"),
    ],
)
def test_anything_but_a_local_database_is_refused_before_connecting(url: str, rule: str) -> None:
    url = url.replace(":pw@", f":{SECRET}@")
    with pytest.raises(Refused) as refused:
        check_target_url(url)
    assert rule in str(refused.value)
    assert SECRET not in str(refused.value)


def test_a_local_database_is_accepted() -> None:
    check_target_url(f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5434/atrium_g15_test")
    check_target_url(f"postgresql+asyncpg://u:{SECRET}@localhost:5433/booking")


# --- Arguments ---------------------------------------------------------------------------


def test_one_selection_is_required_and_the_limit_is_capped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for argv in ([], ["--all-failed", "--booking-id", str(uuid.uuid4())]):
        with pytest.raises(SystemExit):
            retry.parse_args(argv)
    for limit in ("0", "501", "-1"):
        with pytest.raises(SystemExit):
            retry.parse_args(["--all-failed", "--limit", limit])
    with pytest.raises(SystemExit):
        retry.parse_args(["--booking-id", str(uuid.uuid4()), "--limit", "10"])
    with pytest.raises(SystemExit):
        retry.parse_args(["--booking-id", "not-a-uuid"])
    with pytest.raises(SystemExit):
        retry.parse_args(
            [arg for _ in range(MAX_ROWS + 1) for arg in ("--booking-id", str(uuid.uuid4()))]
        )
    capsys.readouterr()

    args = retry.parse_args(["--all-failed"])
    assert (args.selection, args.apply) == (Selection((), 50), False)  # dry run, 50
    assert retry.parse_args(["--all-failed", "--limit", "500", "--apply"]).selection.limit == 500


def test_there_is_no_option_to_set_any_other_state(capsys: pytest.CaptureFixture[str]) -> None:
    for option in ("--state", "--desired", "--mark-synced", "--attempts", "--revision"):
        with pytest.raises(SystemExit):
            retry.parse_args(["--all-failed", option, "synced"])
    capsys.readouterr()


# --- Dry run ----------------------------------------------------------------------------------


async def test_a_dry_run_changes_nothing_and_says_what_it_would_do(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    failed = await booking_with_sync("failed")
    await booking_with_sync("synced", attempts=0)
    before = await all_rows(engine)
    out = Lines()

    assert await run(engine, Selection(), apply=False, out=out) == EXIT_OK

    assert await all_rows(engine) == before  # xmin-level: nothing rewritten either
    assert f"  {failed}: would requeue (revision 1 -> 2)" in out
    assert (
        out[-1]
        == "DRY RUN  would requeue=1 skipped=0 (locked=0). Run again with --apply to requeue."
    )


async def test_with_nothing_failed_there_is_nothing_to_do(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    await booking_with_sync("pending", attempts=2)
    out = Lines()
    assert await run(engine, Selection(), apply=True, out=out) == EXIT_NOTHING
    assert out[-1] == "DONE  requeued=0 skipped=0 (locked=0)"


# --- Apply ----------------------------------------------------------------------------------


async def test_apply_requeues_only_failed_rows_and_keeps_last_error(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    failed = await booking_with_sync("failed", revision=3)
    synced = await booking_with_sync("synced", attempts=0)
    pending = await booking_with_sync("pending", attempts=2)
    leased = await booking_with_sync("pending", attempts=1, leased=True)
    untouched = {b: await row(engine, b) for b in (synced, pending, leased)}

    assert await run(engine, Selection(), apply=True, out=Lines()) == EXIT_OK

    state, revision, attempts, desired, last_error, no_lease, due, _ = await row(engine, failed)
    assert (state, revision, attempts, desired) == ("pending", 4, 0, "present")
    assert last_error == ERROR  # kept until the next attempt replaces it
    assert no_lease and due  # due now; no lease taken
    for booking_id, before in untouched.items():
        assert await row(engine, booking_id) == before


async def test_booking_ids_select_just_those_and_report_every_other_case(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    chosen = await booking_with_sync("failed")
    other_failed = await booking_with_sync("failed")
    synced = await booking_with_sync("synced", attempts=0)
    missing = uuid.uuid4()
    out = Lines()

    code = await run(engine, Selection((chosen, synced, missing, chosen)), apply=True, out=out)

    assert code == EXIT_OK
    assert (await row(engine, chosen))[:2] == ("pending", 2)
    assert (await row(engine, other_failed))[:2] == ("failed", 1)  # not asked for
    assert out[1:] == [
        f"  PASS  Alembic revision {HEAD_REVISION}",
        f"  {chosen}: requeued (revision 1 -> 2)",
        f"  {missing}: skipped, no sync record",
        f"  {synced}: skipped, not failed (state synced)",
        "DONE  requeued=1 skipped=2 (locked=0)",
    ]


async def test_the_limit_takes_the_oldest_failures_first(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    newest = await booking_with_sync("failed", last_attempt_minutes_ago=1)
    oldest = await booking_with_sync("failed", last_attempt_minutes_ago=90)
    middle = await booking_with_sync("failed", last_attempt_minutes_ago=30)
    out = Lines()

    assert await run(engine, Selection(limit=2), apply=True, out=out) == EXIT_OK

    assert [(await row(engine, b))[0] for b in (oldest, middle, newest)] == [
        "pending",
        "pending",
        "failed",
    ]
    assert "  1 other failed row(s) not chosen (beyond the limit, or locked)" in out


async def test_a_row_locked_by_someone_else_is_skipped_not_waited_for(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    locked = await booking_with_sync("failed")
    free = await booking_with_sync("failed")
    async with engine.connect() as other, other.begin():
        await other.execute(
            text("SELECT 1 FROM calendar_sync WHERE booking_id = :id FOR UPDATE"), {"id": locked}
        )
        out = Lines()
        code = await asyncio.wait_for(
            run(engine, Selection((locked, free)), apply=True, out=out), timeout=10
        )

    assert code == EXIT_OK
    assert f"  {locked}: skipped, locked by another transaction; run again later" in out
    assert (await row(engine, locked))[:2] == ("failed", 1)
    assert (await row(engine, free))[:2] == ("pending", 2)


async def test_two_runs_at_once_requeue_each_row_exactly_once(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    ids = [await booking_with_sync("failed") for _ in range(30)]

    results = await asyncio.gather(
        *(run(engine, Selection(limit=MAX_ROWS), apply=True, out=Lines()) for _ in range(4))
    )

    assert EXIT_OK in results
    # Each row once: revision 1 -> 2, never 3, whoever got it.
    assert [(await row(engine, b))[:2] for b in ids] == [("pending", 2)] * 30


async def test_the_workers_pick_a_requeued_row_up_at_its_new_revision(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    """End to end with a fake Google: the script calls nobody; a worker round does."""
    booking_id = await booking_with_sync("failed", revision=5)
    calendar = FakeCalendar()
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    await run(engine, Selection((booking_id,)), apply=True, out=Lines())
    assert calendar.calls == []  # the script itself never reaches Google
    assert await calendar_sync.run_once(sessions, calendar) == 1

    assert calendar.calls == [("create", booking_id)]
    state, revision, attempts, _, last_error, no_lease, _, _ = await row(engine, booking_id)
    assert (state, revision, attempts, last_error, no_lease) == ("synced", 6, 0, None, True)


async def test_a_database_not_at_a_known_revision_is_refused(
    engine: AsyncEngine, booking_with_sync, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    failed = await booking_with_sync("failed")
    monkeypatch.setattr(retry, "KNOWN_REVISIONS", ("0009",))
    out = Lines()

    assert await run(engine, Selection(), apply=True, out=out) == EXIT_REFUSED

    assert out[-1] == (
        f"STOP  Alembic revision is {HEAD_REVISION}, not one of 0009. Nothing was written."
    )
    assert (await row(engine, failed))[0] == "failed"


async def test_an_error_rolls_everything_back(
    engine: AsyncEngine, booking_with_sync, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    ids = [await booking_with_sync("failed") for _ in range(3)]

    async def broken(conn, chosen) -> None:  # noqa: ANN001
        await conn.execute(
            text("UPDATE calendar_sync SET state = 'pending' WHERE booking_id = :id"),
            {"id": ids[0]},
        )
        raise RuntimeError("boom")

    monkeypatch.setattr(retry, "_requeue", broken)
    out = Lines()

    assert await run(engine, Selection(), apply=True, out=out) == EXIT_ERROR

    assert [(await row(engine, b))[0] for b in ids] == ["failed"] * 3
    assert out[-2:] == [
        "FAILED  RuntimeError.",
        "        The transaction was rolled back: nothing was written.",
    ]


async def test_output_names_no_person_title_error_or_credential(
    engine: AsyncEngine, booking_with_sync
) -> None:  # noqa: ANN001
    ids = [await booking_with_sync("failed") for _ in range(2)]
    out = Lines()
    await run(engine, Selection((*ids, uuid.uuid4())), apply=False, out=out)
    await run(engine, Selection(), apply=True, out=out)

    for private in (TITLE, EMAIL, NAME, ERROR, "backendError", SECRET, "password", "token"):
        assert private not in out.text
    assert str(engine.url.password or "unset-password") not in out.text
