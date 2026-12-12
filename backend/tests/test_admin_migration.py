"""Migration 0012 (Office Administrator), and the whole chain to the head with data in it.

Uses the migration helpers of test_room_migrations.py, on the test database only.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import HEAD_REVISION
from tests.test_room_migrations import OTHER_ROOM, Migrations, at

BOOKINGS = "SELECT md5(string_agg(b::text, '#' ORDER BY id)) FROM bookings AS b"
# The columns bookings had before 0012 added cancelled_by and cancel_reason.
BOOKING_COLUMNS = (
    "id, employee_id, title, description, start_at, end_at, status, created_at,"
    " updated_at, room_id, attendee_count"
)


@pytest.fixture
async def mig(
    test_database_url: str, alembic_config: Config, migrated_database: None
) -> AsyncIterator[Migrations]:
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    helper = Migrations(engine, alembic_config)
    await helper.clean()
    try:
        yield helper
    finally:
        await helper.clean()
        await helper.migrate("head")
        await engine.dispose()


async def bookings_digest(mig: Migrations) -> str:
    return await mig.scalar(
        f"SELECT md5(string_agg(ROW({BOOKING_COLUMNS})::text, '#' ORDER BY id)) FROM bookings"
    )


async def seed(mig: Migrations) -> str:
    """Two employees, a second room and three bookings (one cancelled)."""
    first = await mig.employee()
    await mig.add_room()
    await mig.book(first, at(9), at(10))
    await mig.book(first, at(9), at(10), room=OTHER_ROOM)
    await mig.book(first, at(11), at(12), status="cancelled")
    return first


async def test_0012_makes_every_existing_employee_an_ordinary_employee(mig: Migrations) -> None:
    await mig.migrate("0011")
    await seed(mig)
    digest = await bookings_digest(mig)

    await mig.migrate("0012")

    assert await mig.rows("SELECT DISTINCT role FROM employees") == [("employee",)]
    assert await bookings_digest(mig) == digest  # every booking, every original column
    assert await mig.rows(
        "SELECT count(*) FROM bookings WHERE cancelled_by IS NOT NULL OR cancel_reason IS NOT NULL"
    ) == [(0,)]
    assert await mig.scalar("SELECT count(*) FROM admin_audit") == 0
    assert (
        await mig.scalar("SELECT count(*) FROM pg_trigger WHERE tgname = 'admin_audit_append_only'")
        == 1
    )


async def test_0012_downgrade_refuses_while_it_would_lose_an_admin(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.execute(
        "UPDATE employees SET role = 'admin' WHERE id = CAST(:id AS uuid)", id=employee
    )
    before = await mig.snapshot()

    await mig.refuses_downgrade("0011", r"Refusing to downgrade 0012: it would lose 1 admin")

    assert await mig.snapshot() == before


async def test_0012_downgrade_refuses_while_it_would_lose_audit_or_cancellations(
    mig: Migrations,
) -> None:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    await mig.execute(
        "UPDATE bookings SET status = 'cancelled', cancelled_by = CAST(:id AS uuid),"
        " cancel_reason = 'Fire drill'",
        id=employee,
    )
    await mig.execute(
        "INSERT INTO admin_audit (actor_id, action, target_type, target_id)"
        " VALUES (CAST(:id AS uuid), 'room.update', 'room', CAST(:room AS uuid))",
        id=employee,
        room=str(uuid.uuid4()),
    )

    await mig.refuses_downgrade("0011", r"1 admin cancellation record\(s\) and 1 audit row\(s\)")
    assert await mig.revision() == HEAD_REVISION


async def test_0012_downgrades_cleanly_and_upgrades_again(mig: Migrations) -> None:
    await seed(mig)
    digest = await bookings_digest(mig)

    await mig.migrate("0011")

    assert await mig.scalar("SELECT to_regclass('public.admin_audit') IS NULL")
    assert (
        await mig.scalar(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'employees'"
            " AND column_name = 'role'"
        )
        == 0
    )
    assert (
        await mig.scalar("SELECT count(*) FROM pg_proc WHERE proname = 'admin_audit_append_only'")
        == 0
    )
    assert await bookings_digest(mig) == digest
    await mig.migrate("0012")
    assert await bookings_digest(mig) == digest


@pytest.mark.parametrize("start", ["0008", "0010"])
async def test_the_chain_from_an_earlier_release_to_the_head_keeps_every_row(
    mig: Migrations, start: str
) -> None:
    """0008 is the local development database's revision, 0010 the cycle 4-6 release."""
    await mig.migrate(start)
    await seed(mig)
    digest = await bookings_digest(mig)
    rooms = await mig.rows("SELECT id, capacity, description, amenities, is_active FROM rooms")
    employees = await mig.rows(
        "SELECT id, email, full_name, password_hash, is_active FROM employees"
    )

    await mig.migrate("head")

    assert await mig.revision() == HEAD_REVISION
    assert await bookings_digest(mig) == digest
    assert sorted(
        await mig.rows("SELECT id, capacity, description, amenities, is_active FROM rooms")
    ) == sorted(rooms)
    assert (
        await mig.rows("SELECT id, email, full_name, password_hash, is_active FROM employees")
        == employees
    )
    assert await mig.rows("SELECT DISTINCT role FROM employees") == [("employee",)]
    # The calendar_sync and audit tables start empty: nothing is invented for old rows.
    assert await mig.scalar("SELECT count(*) FROM calendar_sync") == 0
    assert await mig.scalar("SELECT count(*) FROM admin_audit") == 0


async def test_a_fresh_database_reaches_the_head_and_can_go_back_to_empty(
    mig: Migrations,
) -> None:
    # Not mig.migrate: "base" sorts after "0012", so it would upgrade.
    await asyncio.to_thread(command.downgrade, mig.config, "base")
    assert await mig.scalar("SELECT to_regclass('public.employees') IS NULL")

    await mig.migrate("head")

    assert await mig.revision() == HEAD_REVISION
    assert await mig.scalar("SELECT count(*) FROM rooms") == 1  # the HQ room
    assert await mig.scalar("SELECT name FROM rooms") == "Classroom"
