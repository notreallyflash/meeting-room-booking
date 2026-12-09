"""Migration 0009 (calendar_sync) and the database rules it adds.

Uses the migration helpers of test_room_migrations.py, on the test database only.
"""

import uuid
from collections.abc import AsyncIterator

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app import calendar_sync
from tests.test_room_migrations import Migrations, at


@pytest.fixture
async def mig(
    test_database_url: str, alembic_config: Config, migrated_database: None
) -> AsyncIterator[Migrations]:
    """As test_room_migrations' `mig`: a clean test database, back at head afterwards."""
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    helper = Migrations(engine, alembic_config)
    await helper.clean()
    try:
        yield helper
    finally:
        await helper.clean()
        await helper.migrate("head")
        await engine.dispose()


async def booking_id(mig: Migrations) -> str:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    return await mig.scalar("SELECT id::text FROM bookings")


async def add_sync(mig: Migrations, booking: str, **columns: object) -> None:
    values = {"booking_id": booking, "desired": "present"} | columns
    names = ", ".join(values)
    placeholders = ", ".join(
        f"CAST(:{name} AS uuid)" if name in ("booking_id", "lease_token") else f":{name}"
        for name in values
    )
    await mig.execute(f"INSERT INTO calendar_sync ({names}) VALUES ({placeholders})", **values)


async def test_0009_adds_only_the_calendar_sync_table(mig: Migrations) -> None:
    await mig.migrate("0008")
    before = await mig.snapshot()
    assert await mig.scalar("SELECT to_regclass('public.calendar_sync') IS NULL")

    await mig.migrate("0009")

    after = await mig.snapshot()
    assert await mig.revision() == "0009"
    for key in ("columns", "constraints", "indexes"):
        assert set(before[key]) <= set(after[key]), f"0009 changed existing {key}"
        added = set(after[key]) - set(before[key])
        # columns and constraints start with the table's name, indexes with their own
        assert added and all("calendar_sync" in row[0] for row in added), key
    index = await mig.scalar(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_calendar_sync_due'"
    )
    # 0009's own predicate; 0011 widens it (test_0011_* below).
    assert index.endswith("WHERE ((state = 'pending'::text) OR (lease_expires_at IS NOT NULL))"), (
        index
    )


async def test_the_worker_claim_uses_the_due_index_not_a_table_scan(mig: Migrations) -> None:
    """The claim query's three arms (due pending work, expired leases, F3 checks) must be
    provable from the index predicate, or every worker round scans every row."""
    await add_sync(mig, await booking_id(mig))
    claim = (
        str(calendar_sync._CLAIM_DUE)
        .replace(":token", f"'{uuid.uuid4()}'")
        .replace(":lease", "180")
        .replace(":limit", "10")
        .replace(":window", "900")
    )
    async with mig.engine.begin() as connection:
        await connection.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join((await connection.execute(text(f"EXPLAIN {claim}"))).scalars())
        await connection.rollback()
    assert "ix_calendar_sync_due" in plan, plan
    assert "Seq Scan on calendar_sync" not in plan, plan


async def test_a_new_row_starts_pending_due_now_with_no_lease(mig: Migrations) -> None:
    booking = await booking_id(mig)
    await add_sync(mig, booking)

    row = await mig.rows(
        "SELECT state, revision, attempts, next_attempt_at <= now(), lease_token,"
        " lease_expires_at, last_error FROM calendar_sync"
    )
    assert row == [("pending", 1, 0, True, None, None, None)]


async def test_the_database_refuses_inconsistent_rows(mig: Migrations) -> None:
    booking = await booking_id(mig)
    bad = [
        ("ck_calendar_sync_desired_valid", {"desired": "maybe"}),
        ("ck_calendar_sync_state_valid", {"state": "done"}),
        ("ck_calendar_sync_revision_positive", {"revision": 0}),
        ("ck_calendar_sync_attempts_not_negative", {"attempts": -1}),
        ("ck_calendar_sync_lease_complete", {"lease_token": str(uuid.uuid4())}),
        ("ck_calendar_sync_last_error_length", {"last_error": "x" * 301}),
        ("fk_calendar_sync_booking_id_bookings", {"booking_id": str(uuid.uuid4())}),
    ]
    for constraint, columns in bad:
        values = {"booking_id": booking, "desired": "present"} | columns
        names = ", ".join(values)
        placeholders = ", ".join(
            f"CAST(:{name} AS uuid)" if name in ("booking_id", "lease_token") else f":{name}"
            for name in values
        )
        await mig.violates(
            constraint, f"INSERT INTO calendar_sync ({names}) VALUES ({placeholders})", **values
        )
    assert await mig.scalar("SELECT count(*) FROM calendar_sync") == 0


async def test_a_booking_with_sync_state_cannot_be_deleted(mig: Migrations) -> None:
    booking = await booking_id(mig)
    await add_sync(mig, booking)

    await mig.violates(
        "fk_calendar_sync_booking_id_bookings",
        "DELETE FROM bookings WHERE id = CAST(:id AS uuid)",
        id=booking,
    )


async def test_0009_downgrade_refuses_while_work_is_pending_or_failed(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    await mig.book(employee, at(11), at(12))
    first, second = [row[0] for row in await mig.rows("SELECT id::text FROM bookings ORDER BY 1")]
    await add_sync(mig, first, state="synced")
    await add_sync(mig, second, state="failed", attempts=8, last_error="503")
    before = await mig.snapshot()

    await mig.refuses_downgrade("0008", r"Refusing to downgrade 0009: 1 booking\(s\) still have")

    assert await mig.snapshot() == before


# The columns bookings has at 0008 (0012 adds two more, which the downgrade removes).
BOOKINGS_AT_0008 = (
    "SELECT id, employee_id, title, description, start_at, end_at, status, room_id,"
    " attendee_count FROM bookings"
)


async def test_0009_downgrades_once_everything_is_synced_and_upgrades_again(
    mig: Migrations,
) -> None:
    booking = await booking_id(mig)
    await add_sync(mig, booking, state="synced")
    bookings_before = await mig.rows(BOOKINGS_AT_0008)

    await mig.migrate("0008")

    assert await mig.scalar("SELECT to_regclass('public.calendar_sync') IS NULL")
    assert await mig.rows(BOOKINGS_AT_0008) == bookings_before
    await mig.migrate("head")
    assert await mig.scalar("SELECT count(*) FROM calendar_sync") == 0


# --- 0011: verify_absent_until (F3) -------------------------------------------------


async def test_0011_adds_one_nullable_column_and_widens_the_due_index(mig: Migrations) -> None:
    booking = await booking_id(mig)
    await mig.migrate("0010")
    await add_sync(mig, booking, state="synced")
    rows_before = await mig.rows("SELECT * FROM calendar_sync")

    await mig.migrate("0011")

    assert await mig.rows(
        "SELECT is_nullable, column_default FROM information_schema.columns"
        " WHERE table_name = 'calendar_sync' AND column_name = 'verify_absent_until'"
    ) == [("YES", None)]
    assert [row[:-1] for row in await mig.rows("SELECT * FROM calendar_sync")] == rows_before
    assert await mig.scalar("SELECT verify_absent_until FROM calendar_sync") is None
    index = await mig.scalar(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_calendar_sync_due'"
    )
    assert index.endswith(
        "WHERE ((state = 'pending'::text) OR (lease_expires_at IS NOT NULL)"
        " OR (verify_absent_until IS NOT NULL))"
    ), index
    assert (
        await mig.scalar("SELECT count(*) FROM pg_indexes WHERE tablename = 'calendar_sync'") == 2
    )  # the primary key and ix_calendar_sync_due: the temporary name is gone


async def test_0011_downgrade_refuses_while_a_window_is_open(mig: Migrations) -> None:
    booking = await booking_id(mig)
    await mig.migrate("0011")
    await add_sync(mig, booking, state="synced", desired="absent")
    await mig.execute("UPDATE calendar_sync SET verify_absent_until = now() + interval '5 minutes'")
    before = await mig.snapshot()

    await mig.refuses_downgrade("0010", r"Refusing to downgrade 0011: 1 booking\(s\) are still")

    assert await mig.snapshot() == before


async def test_0011_downgrades_with_no_window_open_and_upgrades_again(mig: Migrations) -> None:
    booking = await booking_id(mig)
    await mig.migrate("0011")
    await add_sync(mig, booking, state="synced")

    await mig.migrate("0010")

    assert (
        await mig.scalar(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'calendar_sync' AND column_name = 'verify_absent_until'"
        )
        == 0
    )
    index = await mig.scalar(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_calendar_sync_due'"
    )
    assert index.endswith("WHERE ((state = 'pending'::text) OR (lease_expires_at IS NOT NULL))"), (
        index
    )
    assert await mig.scalar("SELECT count(*) FROM calendar_sync") == 1
    await mig.migrate("head")
