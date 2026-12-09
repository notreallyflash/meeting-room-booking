"""Migration 0010: the corporate room names, by fixed id, changing nothing else.

Uses the migration helpers of test_room_migrations.py, on the test database only.
"""

import asyncio
import importlib.util
import logging
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import ModuleType

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.rooms import CORPORATE_RENAMES, HQ_ROOM_ID, HQ_ROOM_NAME, HQ_ROOM_ORIGINAL_NAME
from tests.test_room_migrations import Migrations, at

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from seed_demo_rooms import DEMO_ROOMS  # noqa: E402

HQ = str(HQ_ROOM_ID)
MEETING_ROOM = "00000000-0000-4000-8000-000000000002"
WORKSPACE = "00000000-0000-4000-8000-000000000003"
HUDDLE = "00000000-0000-4000-8000-000000000004"
STRANGER = "22222222-2222-4222-8222-222222222222"

ROOMS = "SELECT r::text FROM rooms r ORDER BY id"
OTHER_FIELDS = (
    "SELECT id::text, capacity, description, amenities, is_active, created_at, updated_at"
    " FROM rooms ORDER BY id"
)
NAMES = "SELECT id::text, name FROM rooms ORDER BY id"
BOOKINGS = "SELECT b::text FROM bookings b ORDER BY id"


def migration_0010() -> ModuleType:
    path = next(Path(__file__).parents[1].glob("alembic/versions/*_0010_*.py"))
    spec = importlib.util.spec_from_file_location("migration_0010", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
async def mig(
    test_database_url: str, alembic_config: Config, migrated_database: None
) -> AsyncIterator[Migrations]:
    """As test_room_migrations' `mig`, starting at 0009 (before the rename)."""
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    helper = Migrations(engine, alembic_config)
    await helper.clean()
    await helper.migrate("0009")
    try:
        yield helper
    finally:
        await helper.clean()
        await helper.migrate("head")
        await engine.dispose()


async def seed_demo_rooms_with_their_old_names(mig: Migrations) -> None:
    """The three demo rooms as scripts/seed_demo_rooms.py inserted them before 0010."""
    for room in DEMO_ROOMS:
        old_name = CORPORATE_RENAMES.get(room.id, (room.name,))[0]
        await mig.execute(
            "INSERT INTO rooms (id, name, capacity, description, amenities)"
            " VALUES (CAST(:id AS uuid), :name, :capacity, :description, :amenities)",
            id=str(room.id),
            name=old_name,
            capacity=room.capacity,
            description=room.description,
            amenities=list(room.amenities),
        )


async def book_in_every_room(mig: Migrations) -> None:
    """A confirmed and a cancelled booking in each room, all at the same time."""
    employee = await mig.employee()
    for room in await mig.rows("SELECT id::text FROM rooms ORDER BY id"):
        await mig.book(employee, at(9), at(10), room=room[0])
        await mig.book(employee, at(9), at(10), room=room[0], status="cancelled")


# --- The migration repeats the application's constants exactly -------------------------


def test_migration_literals_equal_the_application_constants() -> None:
    m10 = migration_0010()
    assert m10.HQ_ROOM_ID == HQ
    assert {uuid.UUID(i): (old, new) for i, old, new in m10.RENAMES} == CORPORATE_RENAMES
    assert CORPORATE_RENAMES[HQ_ROOM_ID] == (HQ_ROOM_ORIGINAL_NAME, HQ_ROOM_NAME)


def test_the_seeded_demo_rooms_carry_the_new_names() -> None:
    new_names = {room_id: new for room_id, (_, new) in CORPORATE_RENAMES.items()}
    for room in DEMO_ROOMS:
        assert room.name == new_names.get(room.id, room.name)


# --- Upgrade ---------------------------------------------------------------------------


async def test_with_only_the_hq_room_it_becomes_the_classroom(mig: Migrations) -> None:
    await book_in_every_room(mig)
    others, bookings = await mig.rows(OTHER_FIELDS), await mig.rows(BOOKINGS)

    await mig.migrate("0010")

    assert await mig.revision() == "0010"
    assert await mig.rows(NAMES) == [(HQ, "Classroom")]
    assert await mig.rows(OTHER_FIELDS) == others
    assert await mig.rows(BOOKINGS) == bookings


async def test_with_the_demo_rooms_three_are_renamed_and_nothing_else_changes(
    mig: Migrations,
) -> None:
    await seed_demo_rooms_with_their_old_names(mig)
    await book_in_every_room(mig)
    others, bookings = await mig.rows(OTHER_FIELDS), await mig.rows(BOOKINGS)
    assert len(bookings) == 8

    await mig.migrate("0010")

    assert await mig.rows(NAMES) == [
        (HQ, "Classroom"),
        (MEETING_ROOM, "Meeting Room"),
        (WORKSPACE, "Workspace"),
        (HUDDLE, "Huddle Room"),  # pending: its purpose is not confirmed (see 0010)
    ]
    # Ids, capacities, descriptions, amenities, flags and timestamps: all as they were.
    assert await mig.rows(OTHER_FIELDS) == others
    # Every booking, confirmed and cancelled, byte for byte, still in its room.
    assert await mig.rows(BOOKINGS) == bookings
    assert await mig.rows(
        "SELECT r.name, b.status, count(*) FROM bookings b JOIN rooms r ON r.id = b.room_id"
        " GROUP BY 1, 2 ORDER BY 1, 2"
    ) == [
        (name, status, 1)
        for name in ("Classroom", "Huddle Room", "Meeting Room", "Workspace")
        for status in ("cancelled", "confirmed")
    ]


async def test_a_room_renamed_by_someone_on_purpose_is_left_alone(mig: Migrations) -> None:
    await seed_demo_rooms_with_their_old_names(mig)
    await mig.execute(
        "UPDATE rooms SET name = 'Executive Suite' WHERE id = CAST(:id AS uuid)",
        id=MEETING_ROOM,
    )

    await mig.migrate("0010")

    names = dict(await mig.rows(NAMES))
    assert names[MEETING_ROOM] == "Executive Suite"
    assert names[HQ] == "Classroom"
    assert names[WORKSPACE] == "Workspace"


async def test_rooms_that_already_have_the_new_names_are_unchanged(mig: Migrations) -> None:
    await mig.execute(
        "INSERT INTO rooms (id, name, capacity) VALUES (CAST(:id AS uuid), 'Workspace', 6)",
        id=WORKSPACE,
    )
    before = await mig.rows("SELECT r::text, xmin::text FROM rooms r WHERE name = 'Workspace'")

    await mig.migrate("0010")

    after = await mig.rows("SELECT r::text, xmin::text FROM rooms r WHERE name = 'Workspace'")
    assert after == before  # not even rewritten


async def test_every_room_considered_is_reported(
    mig: Migrations, caplog: pytest.LogCaptureFixture
) -> None:
    """Absent, already named, renamed on purpose, renamed by 0010: the operator sees each."""
    await mig.execute(
        "INSERT INTO rooms (id, name, capacity) VALUES (CAST(:id AS uuid), 'Executive Suite', 6)",
        id=MEETING_ROOM,
    )
    await mig.execute(
        "INSERT INTO rooms (id, name, capacity) VALUES (CAST(:id AS uuid), 'Workspace', 6)",
        id=WORKSPACE,
    )
    caplog.set_level(logging.INFO, logger="alembic.runtime.migration")

    await mig.migrate("0010")

    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("0010:")]
    assert lines == [
        f"0010: room {HQ}: 'HQ Meeting Room' -> 'Classroom'",
        f"0010: room {MEETING_ROOM} ('Boardroom' -> 'Meeting Room'): has another name; left as is",
        f"0010: room {WORKSPACE} ('Collaboration Room' -> 'Workspace'): already named",
    ]


async def test_a_missing_demo_room_is_reported_as_absent(
    mig: Migrations, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="alembic.runtime.migration")

    await mig.migrate("0010")

    assert f"0010: room {MEETING_ROOM} ('Boardroom' -> 'Meeting Room'): absent" in caplog.messages
    assert await mig.rows(NAMES) == [(HQ, "Classroom")]


@pytest.mark.parametrize("taken", ["Workspace", "workspace", "CLASSROOM"])
async def test_a_new_name_used_by_another_room_refuses_and_changes_nothing(
    mig: Migrations, taken: str
) -> None:
    await seed_demo_rooms_with_their_old_names(mig)
    await mig.execute(
        "INSERT INTO rooms (id, name, capacity) VALUES (CAST(:id AS uuid), :name, 2)",
        id=STRANGER,
        name=taken,
    )
    before = await mig.snapshot()

    with pytest.raises(RuntimeError, match="is already used by room"):
        await mig.migrate("0010")

    assert await mig.snapshot() == before  # revision 0009, every name as it was


async def test_a_booking_being_written_is_waited_for_not_a_spurious_failure(
    mig: Migrations,
) -> None:
    """The app can still be serving while migrations run. A booking written meanwhile
    must not change the bookings checksum between its two readings: 0010 waits for it."""
    employee = await mig.employee()
    async with mig.engine.connect() as writer:
        transaction = await writer.begin()
        await writer.execute(
            text(
                "INSERT INTO bookings (employee_id, title, start_at, end_at)"
                " VALUES (:e, 'Written meanwhile', :s, :x)"
            ),
            {"e": employee, "s": at(9), "x": at(10)},
        )
        migrating = asyncio.create_task(mig.migrate("0010"))
        await asyncio.sleep(1.5)
        assert not migrating.done()  # waiting for the open booking write
        assert await mig.revision() == "0009"
        await transaction.commit()
        await asyncio.wait_for(migrating, timeout=60)

    assert await mig.revision() == "0010"
    assert await mig.scalar("SELECT count(*) FROM bookings") == 1


async def test_a_missing_hq_room_refuses(mig: Migrations) -> None:
    await mig.execute("DELETE FROM rooms WHERE id = CAST(:id AS uuid)", id=HQ)
    try:
        with pytest.raises(RuntimeError, match="the HQ room .0006. is missing"):
            await mig.migrate("0010")
        assert await mig.revision() == "0009"
    finally:
        await mig.execute(
            "INSERT INTO rooms (id, name) VALUES (CAST(:id AS uuid), :name)",
            id=HQ,
            name=HQ_ROOM_ORIGINAL_NAME,
        )


# --- Downgrade -------------------------------------------------------------------------


async def test_downgrade_restores_the_old_names_and_nothing_else(mig: Migrations) -> None:
    await seed_demo_rooms_with_their_old_names(mig)
    await book_in_every_room(mig)
    rooms, bookings = await mig.rows(ROOMS), await mig.rows(BOOKINGS)

    await mig.migrate("0010")
    await mig.migrate("0009")

    assert await mig.revision() == "0009"
    assert await mig.rows(ROOMS) == rooms
    assert await mig.rows(BOOKINGS) == bookings


async def test_downgrade_refuses_when_an_old_name_was_taken_meanwhile(mig: Migrations) -> None:
    await mig.migrate("0010")
    await mig.execute(
        "INSERT INTO rooms (id, name, capacity) VALUES (CAST(:id AS uuid), :name, 4)",
        id=STRANGER,
        name="hq meeting room",
    )

    await mig.refuses_downgrade("0009", "is already used by room")


async def test_down_to_0005_still_works_through_the_rename(mig: Migrations) -> None:
    """The 0006 guard compares the HQ room with 0006's own literal name: 0010's
    downgrade must restore that name first."""
    await mig.migrate("0010")
    await mig.migrate("0005")
    assert await mig.revision() == "0005"
    await mig.migrate("0010")
    assert await mig.rows(NAMES) == [(HQ, "Classroom")]
