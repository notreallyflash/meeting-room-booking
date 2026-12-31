"""Migration 0013 (Meeting Workspace): it adds two empty tables and changes nothing
else, and its downgrade refuses while either holds a row.

Uses the migration helpers of test_room_migrations.py, on the test database only.
"""

from collections.abc import AsyncIterator

import pytest
from alembic.config import Config
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.models import ITEM_TEXT_MAX_LENGTH, NOTES_MAX_LENGTH
from tests.test_room_migrations import Migrations, at, migration

TABLES = "to_regclass('public.meeting_workspaces'), to_regclass('public.meeting_items')"
# Every row of every table that existed before 0013, as text.
EXISTING = (
    "SELECT (SELECT md5(coalesce(string_agg(e::text, '#' ORDER BY id), '')) FROM employees AS e),"
    " (SELECT md5(coalesce(string_agg(b::text, '#' ORDER BY id), '')) FROM bookings AS b),"
    " (SELECT md5(coalesce(string_agg(r::text, '#' ORDER BY id), '')) FROM rooms AS r),"
    " (SELECT count(*) FROM calendar_sync), (SELECT count(*) FROM admin_audit)"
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


def test_migration_literals_equal_the_application_constants() -> None:
    module = migration("0013")
    assert module.NOTES_MAX_LENGTH == NOTES_MAX_LENGTH
    assert module.ITEM_TEXT_MAX_LENGTH == ITEM_TEXT_MAX_LENGTH
    assert module.down_revision == "0012"


async def test_0013_adds_two_empty_tables_and_leaves_existing_data_alone(mig: Migrations) -> None:
    await mig.migrate("0012")
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    await mig.book(employee, at(11), at(12), status="cancelled")
    before = await mig.rows(EXISTING)
    columns = "SELECT table_name, column_name FROM information_schema.columns WHERE"
    columns += " table_schema = 'public' AND table_name NOT LIKE 'meeting_%' ORDER BY 1, 2"
    columns_before = await mig.rows(columns)
    assert await mig.rows(f"SELECT {TABLES}") == [(None, None)]

    await mig.migrate("0013")

    assert await mig.rows(EXISTING) == before  # every existing row, unchanged
    assert await mig.rows(columns) == columns_before  # and every existing column
    assert await mig.scalar("SELECT count(*) FROM meeting_workspaces") == 0
    assert await mig.scalar("SELECT count(*) FROM meeting_items") == 0


async def test_0013_downgrades_cleanly_when_empty_and_upgrades_again(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    before = await mig.rows(EXISTING)

    await mig.migrate("0012")

    assert await mig.rows(f"SELECT {TABLES}") == [(None, None)]
    assert await mig.rows(EXISTING) == before
    await mig.migrate("0013")
    assert await mig.scalar("SELECT count(*) FROM meeting_items") == 0


async def test_0013_refuses_to_downgrade_while_a_workspace_exists(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    booking = str(await mig.scalar("SELECT id FROM bookings"))
    await mig.execute(
        "INSERT INTO meeting_workspaces (booking_id, notes) VALUES (CAST(:b AS uuid), 'Kept')",
        b=booking,
    )
    await mig.execute(
        "INSERT INTO meeting_items (id, booking_id, kind, position, text)"
        " VALUES (gen_random_uuid(), CAST(:b AS uuid), 'decision', 0, 'Kept too')",
        b=booking,
    )

    await mig.refuses_downgrade(
        "0012", r"Refusing to downgrade 0013: it would lose 1 meeting workspace\(s\) and 1 item"
    )

    assert await mig.revision() == "0013"
    assert await mig.scalar("SELECT notes FROM meeting_workspaces") == "Kept"
    assert await mig.scalar("SELECT text FROM meeting_items") == "Kept too"


async def test_one_workspace_per_booking_and_no_item_without_one(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    booking = str(await mig.scalar("SELECT id FROM bookings"))
    insert = "INSERT INTO meeting_workspaces (booking_id) VALUES (CAST(:b AS uuid))"
    await mig.execute(insert, b=booking)

    await mig.violates("pk_meeting_workspaces", insert, b=booking)
    await mig.violates(
        "fk_meeting_workspaces_booking_id_bookings",
        "INSERT INTO meeting_workspaces (booking_id) VALUES (gen_random_uuid())",
    )
    await mig.violates(
        "fk_meeting_items_booking_id_meeting_workspaces",
        "INSERT INTO meeting_items (id, booking_id, kind, position, text)"
        " VALUES (gen_random_uuid(), gen_random_uuid(), 'agenda', 0, 'Orphan')",
    )
    await mig.violates(
        "fk_meeting_items_assignee_id_employees",
        "INSERT INTO meeting_items (id, booking_id, kind, position, text, assignee_id)"
        " VALUES (gen_random_uuid(), CAST(:b AS uuid), 'action', 0, 'T', gen_random_uuid())",
        b=booking,
    )
    await mig.violates(
        "ck_meeting_workspaces_notes_length",
        "UPDATE meeting_workspaces SET notes = repeat('x', 20001)",
    )
