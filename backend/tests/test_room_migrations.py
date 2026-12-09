"""Migrations 0005 to 0008 (rooms) and the database rules they add.

Every test runs against TEST_DATABASE_URL only. Tests that move the schema to an older
revision always bring it back to head, with only the migration-seeded HQ room left.
Alembic runs in a worker thread (env.py starts its own event loop), and each test uses
its own engine without a pool, so no cached statement outlives a schema change.

Two migration guards are deliberately left untested, because the schema before them
makes their condition impossible and a test would have to break that schema first:

* 0007's checksum abort: adding columns with a constant default rewrites no row, and
  bookings has no trigger, so the original columns cannot change during the upgrade.
* 0008's same-room overlap abort: at 0007 the global ex_bookings_no_overlap constraint
  already refuses every pair of overlapping confirmed bookings.

The checksum's sensitivity is tested directly instead.
"""

import asyncio
import importlib.util
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.rooms import (
    AMENITY_CODES,
    HQ_ROOM_ID,
    HQ_ROOM_NAME,
    HQ_ROOM_ORIGINAL_NAME,
    RoomCreate,
    normalise_amenities,
)
from tests.conftest import HEAD_REVISION

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
HQ = str(HQ_ROOM_ID)
OTHER_ROOM = "11111111-1111-4111-8111-111111111111"
MARKER = "mrb:created-by-0005"
T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


def migration(revision: str) -> ModuleType:
    """Loads a migration file as a module, to compare its literals with the app."""
    (path,) = VERSIONS.glob(f"*_{revision}_*.py")
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def at(hour: int, minute: int = 0) -> datetime:
    return T0.replace(hour=hour, minute=minute)


# --- Fixtures and helpers -------------------------------------------------------


@pytest.fixture
async def mig(
    test_database_url: str, alembic_config: Config, migrated_database: None
) -> AsyncIterator["Migrations"]:
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    helper = Migrations(engine, alembic_config)
    await helper.clean()
    try:
        yield helper
    finally:
        await helper.clean()
        await helper.migrate("head")
        await engine.dispose()


class Migrations:
    def __init__(self, engine: AsyncEngine, config: Config) -> None:
        self.engine = engine
        self.config = config

    async def migrate(self, revision: str) -> None:
        current = await self.revision()
        if revision == "head" or revision > current:
            await asyncio.to_thread(command.upgrade, self.config, revision)
        elif revision < current:
            await asyncio.to_thread(command.downgrade, self.config, revision)

    async def revision(self) -> str:
        return await self.scalar("SELECT version_num FROM alembic_version")

    async def scalar(self, sql: str, **params: Any) -> Any:
        async with self.engine.connect() as connection:
            return (await connection.execute(text(sql), params)).scalar()

    async def rows(self, sql: str, **params: Any) -> list[tuple]:
        async with self.engine.connect() as connection:
            return [tuple(row) for row in (await connection.execute(text(sql), params)).all()]

    async def execute(self, sql: str, **params: Any) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(text(sql), params)

    async def violates(self, constraint: str, sql: str, **params: Any) -> None:
        """The statement is refused by the named constraint, and nothing is written."""
        with pytest.raises(IntegrityError) as raised:
            await self.execute(sql, **params)
        assert constraint in str(raised.value)

    async def clean(self) -> None:
        """No employees or bookings, and only the HQ room exactly as 0006 inserted it
        (under the name 0010 gives it, once the database is at 0010 or later)."""
        await self.execute("TRUNCATE employees, login_throttles CASCADE")
        if await self.scalar("SELECT to_regclass('public.rooms') IS NOT NULL"):
            await self.execute("DELETE FROM rooms WHERE id <> CAST(:hq AS uuid)", hq=HQ)
            renamed = await self.revision() >= "0010"  # revisions are zero-padded
            await self.execute(
                "UPDATE rooms SET name = :name, capacity = NULL, description = NULL,"
                " amenities = '{}', is_active = true WHERE id = CAST(:hq AS uuid)",
                hq=HQ,
                name=HQ_ROOM_NAME if renamed else HQ_ROOM_ORIGINAL_NAME,
            )

    async def employee(self) -> str:
        async with self.engine.begin() as connection:
            created = await connection.execute(
                text(
                    "INSERT INTO employees (full_name, email) VALUES ('Migration Test',"
                    " 'migration@example.com') RETURNING id"
                )
            )
            return str(created.scalar_one())

    async def add_room(self, room_id: str = OTHER_ROOM, capacity: int = 6) -> None:
        await self.execute(
            "INSERT INTO rooms (id, name, capacity) VALUES (CAST(:id AS uuid), :name, :capacity)",
            id=room_id,
            name=f"Room {room_id[:4]}",
            capacity=capacity,
        )

    async def book(
        self,
        employee: str,
        start: datetime,
        end: datetime,
        *,
        room: str | None = None,
        status: str = "confirmed",
        **columns: Any,
    ) -> None:
        values = {"employee_id": employee, "title": "Meeting", "start_at": start, "end_at": end}
        values |= {"status": status, **columns}
        if room is not None:
            values["room_id"] = room
        names = ", ".join(values)
        placeholders = ", ".join(f":{name}" for name in values)
        await self.execute(f"INSERT INTO bookings ({names}) VALUES ({placeholders})", **values)

    async def snapshot(self) -> dict[str, list[tuple]]:
        """Schema and data, to prove that a refused downgrade changed nothing."""
        snap = {
            "revision": await self.rows("SELECT version_num FROM alembic_version"),
            "columns": await self.rows(
                "SELECT table_name, column_name, data_type, is_nullable,"
                " coalesce(column_default, '') FROM information_schema.columns"
                " WHERE table_schema = 'public' ORDER BY 1, 2"
            ),
            "constraints": await self.rows(
                "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)"
                " FROM pg_constraint WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2"
            ),
            "indexes": await self.rows(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1"
            ),
            "extensions": await self.rows(
                "SELECT extname, coalesce(obj_description(oid, 'pg_extension'), '')"
                " FROM pg_extension ORDER BY 1"
            ),
            "bookings": await self.rows("SELECT b::text FROM bookings b ORDER BY id"),
            "employees": await self.rows("SELECT e::text FROM employees e ORDER BY id"),
        }
        if await self.scalar("SELECT to_regclass('public.rooms') IS NOT NULL"):
            snap["rooms"] = await self.rows("SELECT r::text FROM rooms r ORDER BY id")
        return snap

    async def refuses_downgrade(self, revision: str, message: str) -> None:
        before = await self.snapshot()
        with pytest.raises(RuntimeError, match=message):
            await self.migrate(revision)
        assert await self.snapshot() == before

    async def extension_state(self) -> list[tuple]:
        """btree_gist's version, schema, owner and comment; empty if not installed."""
        return await self.rows(
            "SELECT extversion, extnamespace::regnamespace::text, extowner::regrole::text,"
            " obj_description(oid, 'pg_extension') FROM pg_extension"
            " WHERE extname = 'btree_gist'"
        )

    async def extension_comment(self) -> tuple[bool, str | None]:
        rows = await self.rows(
            "SELECT obj_description(oid, 'pg_extension') FROM pg_extension"
            " WHERE extname = 'btree_gist'"
        )
        return (bool(rows), rows[0][0] if rows else None)


ORIGINAL = (
    "SELECT id, employee_id, title, description, start_at, end_at, status, created_at,"
    " updated_at FROM bookings ORDER BY id"
)


# --- The migrations repeat the application's constants exactly ----------------


def test_migration_literals_equal_the_application_constants() -> None:
    m5, m6, m7, m8 = (migration(r) for r in ("0005", "0006", "0007", "0008"))
    assert m6.HQ_ROOM_ID == m7.HQ_ROOM_ID == m8.HQ_ROOM_ID == HQ
    assert m6.HQ_ROOM_NAME == HQ_ROOM_ORIGINAL_NAME  # 0010 renames it later
    assert m6.AMENITY_CODES == AMENITY_CODES
    assert m5.MARKER == MARKER


def test_amenity_codes_are_the_five_agreed_codes() -> None:
    assert set(AMENITY_CODES) == {
        "display",
        "video_conferencing",
        "whiteboard",
        "speakerphone",
        "wheelchair_access",
    }


# --- Upgrade from V1 (0004) with existing bookings -----------------------------


async def test_upgrade_from_0004_keeps_every_booking_and_assigns_the_hq_room(
    mig: Migrations,
) -> None:
    await mig.migrate("0004")
    employee = await mig.employee()
    old = datetime(2025, 6, 1, 8, 0, tzinfo=UTC)
    await mig.book(employee, at(9), at(10), created_at=old, updated_at=old)
    await mig.book(employee, at(10), at(11), description="Agenda: budget", updated_at=old)
    await mig.book(employee, at(9, 30), at(10, 30), status="cancelled", description="")
    await mig.book(employee, at(13), at(14), status="cancelled", title="  Spaced title ")
    before = await mig.rows(ORIGINAL)
    assert len(before) == 4

    await mig.migrate("0006")  # bookings is unchanged by 0005 and 0006
    columns = await mig.rows(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = 'bookings' ORDER BY ordinal_position"
    )
    assert tuple(name for (name,) in columns) == migration("0007").ORIGINAL_COLUMNS

    await mig.migrate("head")

    assert await mig.rows(ORIGINAL) == before  # every original column, every value
    assert await mig.rows("SELECT DISTINCT room_id::text FROM bookings") == [(HQ,)]
    assert await mig.scalar("SELECT count(*) FROM bookings WHERE attendee_count IS NULL") == 4
    assert await mig.revision() == HEAD_REVISION


async def test_the_0007_checksum_sees_any_change_including_null_versus_empty(
    mig: Migrations,
) -> None:
    checksum = str(migration("0007").CHECKSUM)
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10), description=None)
    first = (await mig.rows(checksum))[0]

    await mig.execute("UPDATE bookings SET description = ''")
    second = (await mig.rows(checksum))[0]
    await mig.execute("UPDATE bookings SET updated_at = updated_at + interval '1 second'")
    third = (await mig.rows(checksum))[0]

    assert first[0] == second[0] == third[0] == 1
    assert len({first[1], second[1], third[1]}) == 3


async def test_the_hq_room_is_seeded_with_unknown_capacity_and_no_amenities(
    mig: Migrations,
) -> None:
    assert await mig.rows(
        "SELECT id::text, name, capacity, description, amenities, is_active FROM rooms"
    ) == [(HQ, HQ_ROOM_NAME, None, None, [], True)]


async def test_a_booking_without_a_room_lands_in_the_hq_room(mig: Migrations) -> None:
    """V1 code inserts without room_id or attendee_count and keeps working."""
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    assert await mig.rows("SELECT room_id::text, attendee_count FROM bookings") == [(HQ, None)]


# --- btree_gist (0005) -----------------------------------------------------------


async def test_0005_installs_btree_gist_marks_it_and_its_downgrade_removes_it(
    mig: Migrations,
) -> None:
    await mig.migrate("0004")
    if await mig.extension_state():
        pytest.skip("this test database has its own btree_gist; it is never dropped to test this")
    assert await mig.extension_comment() == (False, None)

    await mig.migrate("0005")
    assert await mig.extension_comment() == (True, MARKER)

    await mig.migrate("0004")
    assert await mig.extension_comment() == (False, None)


async def test_a_pre_existing_btree_gist_is_neither_claimed_nor_dropped(mig: Migrations) -> None:
    """Uses the test database's own btree_gist if it has one at 0004; otherwise installs
    one for the test, and afterwards removes only that one."""
    await mig.migrate("0004")
    created_here = False
    try:
        if not await mig.extension_state():
            await mig.execute("CREATE EXTENSION btree_gist")
            created_here = True
        original = await mig.extension_state()
        assert original and original[0][3] != MARKER  # not one that 0005 created

        await mig.migrate("0005")
        assert await mig.extension_state() == original  # used as is, not claimed

        await mig.migrate("0004")
        assert await mig.extension_state() == original  # not dropped
    finally:
        await mig.migrate("0004")  # 0005's downgrade never drops an unmarked extension
        if created_here:
            await mig.execute("DROP EXTENSION IF EXISTS btree_gist RESTRICT")


# --- Room rules (0006) -----------------------------------------------------------


async def test_only_the_hq_room_may_have_an_unknown_capacity(mig: Migrations) -> None:
    await mig.violates(
        "ck_rooms_capacity_valid",
        "INSERT INTO rooms (name, capacity) VALUES ('No capacity', NULL)",
    )
    # The HQ room may be configured, and its capacity is then held to the same range.
    await mig.execute("UPDATE rooms SET capacity = 8 WHERE id = CAST(:hq AS uuid)", hq=HQ)
    await mig.violates(
        "ck_rooms_capacity_valid",
        "UPDATE rooms SET capacity = 0 WHERE id = CAST(:hq AS uuid)",
        hq=HQ,
    )
    await mig.execute("UPDATE rooms SET capacity = NULL WHERE id = CAST(:hq AS uuid)", hq=HQ)


@pytest.mark.parametrize("capacity", [0, -1, 501, 10_000])
async def test_capacity_outside_1_to_500_is_refused(mig: Migrations, capacity: int) -> None:
    await mig.violates(
        "ck_rooms_capacity_valid",
        "INSERT INTO rooms (name, capacity) VALUES ('Bad', :capacity)",
        capacity=capacity,
    )


@pytest.mark.parametrize("capacity", [1, 500])
async def test_capacity_1_to_500_is_accepted(mig: Migrations, capacity: int) -> None:
    await mig.execute(
        "INSERT INTO rooms (name, capacity) VALUES ('Edge', :capacity)", capacity=capacity
    )
    assert await mig.scalar("SELECT capacity FROM rooms WHERE name = 'Edge'") == capacity


@pytest.mark.parametrize(
    "amenities",
    [
        "{projector}",
        "{display,Display}",
        "{display,NULL}",
        "{{display},{whiteboard}}",
        "{" + ",".join(["display"] * 21) + "}",
        '{""}',
    ],
)
async def test_unknown_or_malformed_amenities_are_refused(mig: Migrations, amenities: str) -> None:
    await mig.violates(
        "ck_rooms_amenities_valid",
        "INSERT INTO rooms (name, capacity, amenities)"
        " VALUES ('Bad', 4, CAST(CAST(:a AS text) AS text[]))",
        a=amenities,
    )


async def test_known_amenities_are_accepted(mig: Migrations) -> None:
    await mig.execute(
        "INSERT INTO rooms (name, capacity, amenities)"
        " VALUES ('Good', 4, CAST(CAST(:a AS text) AS text[]))",
        a="{" + ",".join(AMENITY_CODES) + "}",
    )
    found = await mig.scalar(
        "SELECT count(*) FROM rooms WHERE amenities @> ARRAY['display', 'whiteboard']"
    )
    assert found == 1
    # The database bounds the array at 20 entries; removing duplicates is the API's job.
    await mig.execute(
        "INSERT INTO rooms (name, capacity, amenities)"
        " VALUES ('Twenty', 4, CAST(CAST(:a AS text) AS text[]))",
        a="{" + ",".join(["display"] * 20) + "}",
    )


@pytest.mark.parametrize(
    ("name", "constraint"),
    [
        ("", "ck_rooms_name_not_blank"),
        ("   ", "ck_rooms_name_not_blank"),
        ("x" * 101, "ck_rooms_name_not_blank"),
        (" Board room", "ck_rooms_name_trimmed"),
        ("Board room ", "ck_rooms_name_trimmed"),
        (f" {HQ_ROOM_NAME} ", "ck_rooms_name_trimmed"),  # else it would sit beside HQ
    ],
)
async def test_room_names_must_be_trimmed_and_1_to_100_characters(
    mig: Migrations, name: str, constraint: str
) -> None:
    await mig.violates(
        constraint, "INSERT INTO rooms (name, capacity) VALUES (:name, 4)", name=name
    )


async def test_room_names_are_unique_ignoring_case(mig: Migrations) -> None:
    await mig.add_room()  # "Room 1111"
    for duplicate in (HQ_ROOM_NAME.upper(), HQ_ROOM_NAME.lower(), "room 1111", "ROOM 1111"):
        await mig.violates(
            "uq_rooms_lower_name",
            "INSERT INTO rooms (name, capacity) VALUES (:name, 4)",
            name=duplicate,
        )


async def test_the_longest_name_and_description_are_accepted_and_no_longer(
    mig: Migrations,
) -> None:
    await mig.execute(
        "INSERT INTO rooms (name, capacity, description) VALUES (:name, 4, :description)",
        name="n" * 100,
        description="d" * 1000,
    )
    await mig.violates(
        "ck_rooms_description_length",
        "INSERT INTO rooms (name, capacity, description) VALUES ('Longer', 4, :description)",
        description="d" * 1001,
    )


# --- Booking room and attendee rules (0007) ---------------------------------------


@pytest.mark.parametrize("count", [0, -2, 501])
async def test_attendee_count_outside_1_to_500_is_refused(mig: Migrations, count: int) -> None:
    employee = await mig.employee()
    with pytest.raises(IntegrityError, match="ck_bookings_attendee_count_valid"):
        await mig.book(employee, at(9), at(10), attendee_count=count)


async def test_a_booking_must_refer_to_an_existing_room(mig: Migrations) -> None:
    employee = await mig.employee()
    with pytest.raises(IntegrityError, match="fk_bookings_room_id_rooms"):
        await mig.book(employee, at(9), at(10), room=str(uuid.uuid4()))


async def test_a_room_with_bookings_cannot_be_deleted(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.add_room()
    await mig.book(employee, at(9), at(10), room=OTHER_ROOM)
    await mig.violates(
        "fk_bookings_room_id_rooms",
        "DELETE FROM rooms WHERE id = CAST(:id AS uuid)",
        id=OTHER_ROOM,
    )


# --- Room-scoped overlap protection (0008) -----------------------------------------


async def test_overlaps_are_refused_in_the_same_room_but_allowed_across_rooms(
    mig: Migrations,
) -> None:
    employee = await mig.employee()
    await mig.add_room()
    await mig.book(employee, at(10), at(11))  # HQ

    with pytest.raises(IntegrityError, match="ex_bookings_room_no_overlap"):
        await mig.book(employee, at(10, 30), at(11, 30))  # HQ again
    await mig.book(employee, at(10, 30), at(11, 30), room=OTHER_ROOM)  # another room
    await mig.book(employee, at(10, 30), at(11, 30), status="cancelled")  # cancelled: no block
    await mig.book(employee, at(11), at(12))  # adjacent in HQ

    assert await mig.scalar("SELECT count(*) FROM bookings") == 4


async def test_only_the_room_scoped_constraint_remains(mig: Migrations) -> None:
    names = await mig.rows(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'public.bookings'::regclass"
        " AND contype = 'x'"
    )
    assert names == [("ex_bookings_room_no_overlap",)]


# --- Downgrade refusals: nothing changes ---------------------------------------------


async def test_0008_downgrade_refuses_when_bookings_overlap_across_rooms(
    mig: Migrations,
) -> None:
    employee = await mig.employee()
    await mig.add_room()
    await mig.book(employee, at(10), at(11))
    await mig.book(employee, at(10), at(11), room=OTHER_ROOM)
    await mig.refuses_downgrade("0007", "Refusing to downgrade 0008: 1 pair")


async def test_0008_downgrade_refuses_while_another_room_exists(mig: Migrations) -> None:
    await mig.add_room()  # no bookings at all: the room's configuration would still be lost
    await mig.refuses_downgrade("0007", "Refusing to downgrade 0008: rooms other than")


async def test_0007_downgrade_refuses_while_another_room_exists(mig: Migrations) -> None:
    await mig.migrate("0007")
    await mig.add_room()
    await mig.refuses_downgrade("0006", "Refusing to downgrade 0007: rooms other than")


async def test_0007_downgrade_refuses_while_bookings_belong_to_another_room(
    mig: Migrations,
) -> None:
    employee = await mig.employee()
    await mig.migrate("0007")
    await mig.add_room()
    await mig.book(employee, at(9), at(10), room=OTHER_ROOM, status="cancelled")
    await mig.refuses_downgrade("0006", "Refusing to downgrade 0007: rooms other than")


async def test_0007_downgrade_refuses_while_an_attendee_count_is_recorded(
    mig: Migrations,
) -> None:
    employee = await mig.employee()
    await mig.migrate("0007")
    await mig.book(employee, at(9), at(10), attendee_count=4)
    await mig.refuses_downgrade("0006", "Refusing to downgrade 0007: bookings have recorded")


async def test_0006_downgrade_refuses_while_another_room_exists(mig: Migrations) -> None:
    await mig.migrate("0006")
    await mig.add_room()
    await mig.refuses_downgrade("0005", "Refusing to downgrade 0006")


@pytest.mark.parametrize(
    "change",
    [
        "name = 'Renamed HQ'",
        "capacity = 8",
        "description = 'Third floor'",
        "description = ''",
        "amenities = '{display}'",
        "is_active = false",
    ],
)
async def test_0006_downgrade_refuses_when_any_hq_field_was_edited(
    mig: Migrations, change: str
) -> None:
    await mig.migrate("0006")
    await mig.execute(f"UPDATE rooms SET {change} WHERE id = CAST(:hq AS uuid)", hq=HQ)
    await mig.refuses_downgrade("0005", "Refusing to downgrade 0006")


async def test_a_refused_step_undoes_the_whole_multi_step_downgrade(mig: Migrations) -> None:
    """head -> 0005 runs the 0009 to 0006 downgrades in one transaction: 0006 refuses
    last, and the steps before it are rolled back too."""
    await mig.execute("UPDATE rooms SET capacity = 8 WHERE id = CAST(:hq AS uuid)", hq=HQ)
    await mig.refuses_downgrade("0005", "Refusing to downgrade 0006")
    assert await mig.revision() == HEAD_REVISION


async def test_a_clean_database_downgrades_to_0004_and_upgrades_again(mig: Migrations) -> None:
    employee = await mig.employee()
    await mig.book(employee, at(9), at(10))
    before = await mig.rows(ORIGINAL)

    await mig.migrate("0004")
    assert await mig.scalar("SELECT to_regclass('public.rooms') IS NULL")
    assert await mig.rows(ORIGINAL) == before
    names = await mig.rows(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'public.bookings'::regclass"
        " AND contype = 'x'"
    )
    assert names == [("ex_bookings_no_overlap",)]

    await mig.migrate("head")
    assert await mig.rows(ORIGINAL) == before


# --- Schemas and constants ---------------------------------------------------------


def test_new_rooms_require_a_capacity_from_1_to_500() -> None:
    with pytest.raises(ValueError):
        RoomCreate(name="No capacity")  # type: ignore[call-arg]
    for bad in (0, 501, None, "8", 8.0):
        with pytest.raises(ValueError):
            RoomCreate(name="Bad", capacity=bad)  # type: ignore[arg-type]
    assert RoomCreate(name=" Board room ", capacity=1).name == "Board room"
    assert RoomCreate(name="Big", capacity=500).capacity == 500


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_room_names_must_be_1_to_100_characters_after_trimming(name: str) -> None:
    with pytest.raises(ValueError):
        RoomCreate(name=name, capacity=4)


def test_room_name_and_description_limits() -> None:
    assert RoomCreate(name="n" * 100, capacity=4).name == "n" * 100
    assert RoomCreate(name="A", capacity=4, description="d" * 1000).description == "d" * 1000
    with pytest.raises(ValueError):
        RoomCreate(name="A", capacity=4, description="d" * 1001)


def test_room_amenities_are_validated_and_normalised() -> None:
    room = RoomCreate(name="A", capacity=4, amenities=["whiteboard", "display", "display"])
    assert room.amenities == ["display", "whiteboard"]
    with pytest.raises(ValueError, match="projector"):
        RoomCreate(name="A", capacity=4, amenities=["projector"])
    with pytest.raises(ValueError, match="unknown amenity codes"):
        RoomCreate(name="A", capacity=4, amenities=[""])
    assert normalise_amenities([]) == []


def test_room_amenities_are_limited_to_20_entries() -> None:
    assert RoomCreate(name="A", capacity=4, amenities=["display"] * 20).amenities == ["display"]
    with pytest.raises(ValueError):
        RoomCreate(name="A", capacity=4, amenities=["display"] * 21)
