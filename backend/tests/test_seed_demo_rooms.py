"""scripts/seed_demo_rooms.py: local-only, insert-only, one transaction, HQ untouched.

The target and server checks are pure functions, tested with crafted inputs. The
seeding itself runs against the test database (never the development one), with
expectations naming that database; the engine fixture removes every room but HQ
afterwards.
"""

import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.rooms import HQ_ROOM_ID, RoomCreate

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import seed_demo_rooms as seed  # noqa: E402
from seed_demo_rooms import (  # noqa: E402
    DEMO_ROOMS,
    LOCAL,
    Expected,
    Refused,
    ServerState,
    check_server,
    check_target_url,
)

from tests.conftest import HEAD_REVISION  # noqa: E402

SECRET = "pw-marker-7f3a"  # must never appear in any message
# Head of the migrations, where the disposable test database is. The script's LOCAL pin
# is a different target: the development database on 5433, which stays at 0008.
TEST_DB_REVISION = HEAD_REVISION
GOOD_URL = f"postgresql+asyncpg://booking:{SECRET}@127.0.0.1:5433/booking"
MEETING_ROOM, WORKSPACE, HUDDLE = DEMO_ROOMS


# --- The demo rooms themselves -----------------------------------------------------------


def test_the_local_target_is_the_development_database_still_at_0008() -> None:
    # Moves only when the owner upgrades that database; never with the test database.
    assert LOCAL == Expected("127.0.0.1", 5433, "booking", 16, "0008")
    assert LOCAL.revision != TEST_DB_REVISION


def test_demo_rooms_are_the_approved_rooms_with_fixed_ids() -> None:
    assert [(str(r.id), r.name, r.capacity) for r in DEMO_ROOMS] == [
        ("00000000-0000-4000-8000-000000000002", "Meeting Room", 10),
        ("00000000-0000-4000-8000-000000000003", "Workspace", 6),
        ("00000000-0000-4000-8000-000000000004", "Huddle Room", 4),
    ]
    assert str(HQ_ROOM_ID) == "00000000-0000-4000-8000-000000000001"  # the convention followed
    assert MEETING_ROOM.amenities == (
        "display",
        "speakerphone",
        "video_conferencing",
        "wheelchair_access",
    )
    assert WORKSPACE.amenities == ("display", "video_conferencing", "whiteboard")
    assert HUDDLE.amenities == ("display", "whiteboard")


@pytest.mark.parametrize("room", DEMO_ROOMS, ids=lambda r: r.name)
def test_each_demo_room_is_a_valid_api_room_stored_as_the_api_would(room) -> None:
    created = RoomCreate(
        name=room.name,
        capacity=room.capacity,
        description=room.description,
        amenities=list(room.amenities),
    )
    assert (created.name, created.capacity, created.description) == (
        room.name,
        room.capacity,
        room.description,
    )
    assert created.amenities == list(room.amenities)  # already normalised (known, sorted)


# --- Target checks: before connecting ------------------------------------------------------


def test_the_exact_local_database_is_accepted() -> None:
    check_target_url(GOOD_URL, LOCAL)


@pytest.mark.parametrize(
    ("url", "rule"),
    [
        (f"postgresql+asyncpg://u:{SECRET}@localhost:5433/booking", "host 127.0.0.1"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.2:5433/booking", "host 127.0.0.1"),
        (f"postgresql+asyncpg://u:{SECRET}@[::1]:5433/booking", "host 127.0.0.1"),
        (f"postgresql+asyncpg://u:{SECRET}@10.0.0.5:5433/booking", "host 127.0.0.1"),
        (f"postgresql+asyncpg://u:{SECRET}@ep-demo-123.eu-central-1.aws.neon.tech/booking", "host"),
        (f"postgresql+asyncpg://u:{SECRET}@db.example.supabase.co:5432/booking", "host"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5432/booking", "port 5433"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:55322/booking", "port 5433"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1/booking", "port 5433"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5433/booking_test", "database 'booking'"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5433/Booking", "database 'booking'"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5433/postgres", "database 'booking'"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5433", "database 'booking'"),
        (f"postgresql://u:{SECRET}@127.0.0.1:5433/booking", "postgresql+asyncpg"),
        (f"postgresql+psycopg://u:{SECRET}@127.0.0.1:5433/booking", "postgresql+asyncpg"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5433/booking?host=10.0.0.5", "override"),
        (f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5433/booking?port=5432", "override"),
        (f"not a url {SECRET}", "not a valid URL"),
    ],
)
def test_any_other_target_is_refused_without_revealing_the_url(url: str, rule: str) -> None:
    with pytest.raises(Refused) as refused:
        check_target_url(url, LOCAL)
    assert rule in str(refused.value)
    assert SECRET not in str(refused.value)
    assert "u:" not in str(refused.value)


# --- Server checks: after connecting -------------------------------------------------------

GOOD_STATE = ServerState(
    database="booking", version="16.16", version_num=160016, revisions=("0008",)
)


def test_postgresql_16_at_revision_0008_is_accepted() -> None:
    check_server(GOOD_STATE, LOCAL)


@pytest.mark.parametrize(
    ("state", "rule"),
    [
        (ServerState("booking_test", "16.16", 160016, ("0008",)), "connected to database"),
        (ServerState("postgres", "16.16", 160016, ("0008",)), "connected to database"),
        (ServerState("booking", "15.8", 150008, ("0008",)), "PostgreSQL 15.8"),
        (ServerState("booking", "17.12", 170012, ("0008",)), "PostgreSQL 17.12"),
        (ServerState("booking", "18.7", 180007, ("0008",)), "PostgreSQL 18.7"),
        (ServerState("booking", "16.16", 160016, ("0007",)), "Alembic revision is 0007"),
        (ServerState("booking", "16.16", 160016, ("0009",)), "Alembic revision is 0009"),
        (ServerState("booking", "16.16", 160016, ("0010",)), "Alembic revision is 0010"),
        (ServerState("booking", "16.16", 160016, ()), "Alembic revision is none"),
        (
            ServerState("booking", "16.16", 160016, ("0008", "0007")),
            "Alembic revision is 0008, 0007",
        ),
    ],
)
def test_wrong_database_version_or_revision_is_refused(state: ServerState, rule: str) -> None:
    with pytest.raises(Refused) as refused:
        check_server(state, LOCAL)
    assert rule in str(refused.value)


# --- The command line ----------------------------------------------------------------------


def test_dry_run_is_the_default_and_only_apply_is_accepted() -> None:
    assert seed.parse_args([]).apply is False
    assert seed.parse_args(["--apply"]).apply is True
    with pytest.raises(SystemExit):
        seed.parse_args(["--force"])


def test_main_refuses_a_wrong_target_before_connecting_and_prints_no_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        seed, "load_database_url", lambda: f"postgresql+asyncpg://u:{SECRET}@127.0.0.1:5432/booking"
    )

    def must_not_connect(*args: object, **kwargs: object) -> None:
        raise AssertionError("connected to a refused target")

    monkeypatch.setattr(seed, "create_async_engine", must_not_connect)

    assert seed.main(["--apply"]) == seed.EXIT_REFUSED
    output = capsys.readouterr().out
    assert "port 5433" in output
    assert SECRET not in output and "5432/booking" not in output


def test_main_stops_when_the_settings_cannot_be_loaded(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> str:
        raise ValueError(f"DATABASE_URL=postgresql://u:{SECRET}@host/db is invalid")

    monkeypatch.setattr(seed, "load_database_url", broken)

    assert seed.main([]) == seed.EXIT_REFUSED
    assert SECRET not in capsys.readouterr().out


# --- Seeding, against the test database ----------------------------------------------------


@pytest.fixture
async def expected(engine: AsyncEngine) -> Expected:
    """The test database, as LOCAL names the development one. The server's own major
    version is used here; refusing other versions is covered by the pure checks above."""
    async with engine.connect() as conn:
        database = await conn.scalar(text("SELECT current_database()"))
        version_num = int(await conn.scalar(text("SHOW server_version_num")))
    assert database.endswith("_test")
    # The test database is at head; the development database's pin is LOCAL's own.
    return Expected("127.0.0.1", 5433, database, version_num // 10000, TEST_DB_REVISION)


async def rows(engine: AsyncEngine) -> dict[uuid.UUID, tuple]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT id, name, capacity, description, amenities, is_active, xmin::text"
                " FROM rooms"
            )
        )
        return {row.id: tuple(row) for row in result}


async def hq_bytes(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        return await seed.hq_fingerprint(conn)


@pytest.fixture
async def hq_untouched(engine: AsyncEngine):
    """Asserts after the test that the HQ row, and its xmin, are exactly as before."""
    before = await hq_bytes(engine)
    assert before is not None
    yield
    assert await hq_bytes(engine) == before


async def add_room(engine: AsyncEngine, **values: object) -> None:
    columns = {"capacity": 6, "description": None, "amenities": [], "is_active": True, **values}
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO rooms (id, name, capacity, description, amenities, is_active)"
                " VALUES (:id, :name, :capacity, :description, :amenities, :is_active)"
            ),
            columns,
        )


def demo_values(room) -> tuple:
    return (room.id, room.name, room.capacity, room.description, list(room.amenities), True)


async def test_the_default_dry_run_writes_nothing_in_a_read_only_transaction(
    engine: AsyncEngine, expected: Expected, hq_untouched: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_only: list[str] = []
    original = seed.read_server_state

    async def spy(conn):
        read_only.append(await conn.scalar(text("SHOW transaction_read_only")))
        return await original(conn)

    monkeypatch.setattr(seed, "read_server_state", spy)
    before = await rows(engine)
    lines: list[str] = []

    code = await seed.run(engine, apply=False, expected=expected, out=lines.append)

    assert code == seed.EXIT_OK
    assert read_only == ["on"]
    assert await rows(engine) == before  # only HQ, untouched
    assert [line for line in lines if "would create" in line] == [
        f"  {room.name} ({room.id}): would create" for room in DEMO_ROOMS
    ]
    assert lines[-1] == "DRY RUN  nothing was written. Run again with --apply to create 3 room(s)."


async def test_the_first_apply_creates_exactly_the_three_rooms(
    engine: AsyncEngine, expected: Expected, hq_untouched: None
) -> None:
    lines: list[str] = []

    assert await seed.run(engine, apply=True, expected=expected, out=lines.append) == seed.EXIT_OK

    found = await rows(engine)
    assert set(found) == {HQ_ROOM_ID, *(room.id for room in DEMO_ROOMS)}
    for room in DEMO_ROOMS:
        assert found[room.id][:6] == demo_values(room)
        assert f"  {room.name}: created" in lines
    assert lines[-1] == "DONE  3 room(s) created in one transaction. The HQ room unchanged."


async def test_a_second_apply_creates_nothing_and_changes_nothing(
    engine: AsyncEngine, expected: Expected, hq_untouched: None
) -> None:
    assert await seed.run(engine, apply=True, expected=expected, out=lambda _: None) == seed.EXIT_OK
    after_first = await rows(engine)
    lines: list[str] = []

    assert await seed.run(engine, apply=True, expected=expected, out=lines.append) == seed.EXIT_OK

    assert await rows(engine) == after_first  # same rows, same xmin: nothing rewritten
    assert len(after_first) == 4
    assert [line for line in lines if "exists, matches" in line] == [
        f"  {room.name} ({room.id}): exists, matches" for room in DEMO_ROOMS
    ]
    assert lines[-1] == "DONE  0 room(s) created in one transaction. The HQ room unchanged."


async def test_existing_rooms_that_differ_are_reported_and_left_unchanged(
    engine: AsyncEngine, expected: Expected, hq_untouched: None
) -> None:
    # Meeting Room at its fixed id, with other details; a "huddle room" under another id.
    await add_room(
        engine, id=MEETING_ROOM.id, name="Meeting Room", capacity=12, amenities=["display"]
    )
    other_id = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
    await add_room(engine, id=other_id, name="huddle room", capacity=4, is_active=False)
    before = await rows(engine)
    lines: list[str] = []

    assert await seed.run(engine, apply=True, expected=expected, out=lines.append) == seed.EXIT_OK

    after = await rows(engine)
    assert after[MEETING_ROOM.id] == before[MEETING_ROOM.id]  # including xmin: never written
    assert after[other_id] == before[other_id]
    assert HUDDLE.id not in after  # its name is taken: no second Huddle Room
    assert after[WORKSPACE.id][:6] == demo_values(WORKSPACE)
    assert (
        f"  Meeting Room ({MEETING_ROOM.id}): exists but differs (left unchanged): "
        "capacity, description, amenities"
    ) in lines
    assert (
        f"  Huddle Room ({HUDDLE.id}): exists but differs (left unchanged): "
        "id, name, description, amenities, is_active"
    ) in lines
    assert lines[-1] == "DONE  1 room(s) created in one transaction. The HQ room unchanged."


async def test_a_fixed_id_used_by_a_different_room_stops_everything(
    engine: AsyncEngine, expected: Expected, hq_untouched: None
) -> None:
    await add_room(engine, id=WORKSPACE.id, name="Quiet Room", capacity=2)
    before = await rows(engine)

    for apply in (False, True):
        lines: list[str] = []
        code = await seed.run(engine, apply=apply, expected=expected, out=lines.append)

        assert code == seed.EXIT_CONFLICT
        assert (
            f"  Workspace ({WORKSPACE.id}): CONFLICT (left unchanged): "
            "its fixed id belongs to another room"
        ) in lines
        assert await rows(engine) == before  # not even Meeting Room or Huddle Room was created


async def test_a_failure_during_insertion_rolls_back_every_insert(
    engine: AsyncEngine, expected: Expected, hq_untouched: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = seed.insert_room
    inserted: list[str] = []

    async def fail_on_the_third(conn, room):
        if len(inserted) == 2:
            await conn.execute(text("SELECT 1/0"))  # a real database error, mid-transaction
        await original(conn, room)
        inserted.append(room.name)

    monkeypatch.setattr(seed, "insert_room", fail_on_the_third)
    before = await rows(engine)
    lines: list[str] = []

    code = await seed.run(engine, apply=True, expected=expected, out=lines.append)

    assert code == seed.EXIT_ERROR
    assert inserted == ["Meeting Room", "Workspace"]  # both were inserted ...
    assert await rows(engine) == before  # ... and both were rolled back
    assert "FAILED  DBAPIError (SQLSTATE 22012)." in lines
    assert not any("division by zero" in line for line in lines)  # no driver message


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"database": "booking"}, "connected to database"),
        ({"server_major": 99}, "not 99"),
        ({"revision": "0007"}, f"Alembic revision is {TEST_DB_REVISION}, not exactly 0007"),
    ],
)
async def test_a_connected_database_that_is_not_the_expected_one_is_refused(
    engine: AsyncEngine, expected: Expected, hq_untouched: None, change: dict, rule: str
) -> None:
    wrong = Expected(**{**expected.__dict__, **change})
    before = await rows(engine)
    lines: list[str] = []

    assert await seed.run(engine, apply=True, expected=wrong, out=lines.append) == seed.EXIT_REFUSED

    assert any(rule in line for line in lines)
    assert await rows(engine) == before
