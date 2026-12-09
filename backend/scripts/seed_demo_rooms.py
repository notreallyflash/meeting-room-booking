"""Add the three demo rooms to the LOCAL development database. Local only.

    cd backend
    .venv\\Scripts\\python scripts\\seed_demo_rooms.py            # dry run: shows the plan
    .venv\\Scripts\\python scripts\\seed_demo_rooms.py --apply    # creates missing rooms

What it does
* Inserts Meeting Room, Workspace and Huddle Room with fixed ids
  (00000000-0000-4000-8000-000000000002 to ...0004, after the HQ room's ...0001).
* Insert only. An existing room is never updated, deactivated or deleted, and the
  HQ room is never written at all. Running it again changes nothing.
* Each demo room is reported as one of:
    would create / created
    exists, matches
    exists but differs (left unchanged): <fields>
        - the same id with other details, or a room with the same name
          (case-insensitive) under another id
  A fixed id already used by a room with a different name is a conflict: the
  script stops before writing anything and leaves every room as it is.
* All inserts run in one transaction: any failure rolls every one of them back.
  The dry run uses a read-only transaction.

Which database
* Only the app's own DATABASE_URL (backend settings, .env), and only if it is
  exactly postgresql+asyncpg on 127.0.0.1, port 5433, database "booking", with no
  host or port override in its query. Anything else is refused before connecting.
* Once connected: current_database() must be "booking", the server PostgreSQL 16,
  and the Alembic revision exactly 0008. Otherwise nothing is read further.
  The development database stays at 0008 until its owner upgrades it; this pin moves
  only then. (The test database is at head; the tests pass their own expectation.)
* The rooms carry their corporate names (migration 0010). On a 0008 database the HQ
  room is still "HQ Meeting Room", so they never clash with it; when the database is
  later upgraded, 0010 finds them already named and leaves them unchanged.
* Neon, Render, Supabase and port 5432 are refused by the rules above.

Never printed: the URL or any part of it beyond the fixed host, port and database
named above, credentials, or error details that could quote them.

Exit status: 0 done (or dry run), 1 refused (target or preflight), 2 conflict
(nothing written), 3 error (rolled back, nothing written), 130 interrupted.
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from sqlalchemy import func, or_, select, text  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.models import Room  # noqa: E402
from app.rooms import HQ_ROOM_ID, HQ_ROOM_NAME, HQ_ROOM_ORIGINAL_NAME  # noqa: E402
from tests.db_safety import LOOPBACK, _endpoints  # noqa: E402

EXIT_OK, EXIT_REFUSED, EXIT_CONFLICT, EXIT_ERROR, EXIT_INTERRUPTED = 0, 1, 2, 3, 130
CONNECT_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class Expected:
    """The one database this script may write to."""

    host: str
    port: int
    database: str
    server_major: int
    revision: str

    def describe(self) -> str:
        return f"{self.host}:{self.port}, database {self.database}"


LOCAL = Expected(host="127.0.0.1", port=5433, database="booking", server_major=16, revision="0008")


@dataclass(frozen=True)
class DemoRoom:
    id: uuid.UUID
    name: str
    capacity: int
    description: str
    amenities: tuple[str, ...]  # sorted, as the API stores them (app.rooms.normalise_amenities)


DEMO_ROOMS: tuple[DemoRoom, ...] = (
    DemoRoom(
        id=uuid.UUID("00000000-0000-4000-8000-000000000002"),
        name="Meeting Room",
        capacity=10,
        description="Large meeting table for leadership reviews and client meetings.",
        amenities=("display", "speakerphone", "video_conferencing", "wheelchair_access"),
    ),
    DemoRoom(
        id=uuid.UUID("00000000-0000-4000-8000-000000000003"),
        name="Workspace",
        capacity=6,
        description="Flexible room for team workshops and brainstorming.",
        amenities=("display", "video_conferencing", "whiteboard"),
    ),
    DemoRoom(
        id=uuid.UUID("00000000-0000-4000-8000-000000000004"),
        name="Huddle Room",
        capacity=4,
        description="Small room for quick stand-ups and one-to-one conversations.",
        amenities=("display", "whiteboard"),
    ),
)

# The HQ room is never a demo room, by id or by name.
assert all(r.id != HQ_ROOM_ID for r in DEMO_ROOMS)
# Under either of its names: before 0010 (a 0008 database) and from 0010 on.
_HQ_NAMES = (HQ_ROOM_NAME.lower(), HQ_ROOM_ORIGINAL_NAME.lower())
assert all(r.name.lower() not in _HQ_NAMES for r in DEMO_ROOMS)


class Refused(Exception):
    """The target or the database is not the one this script may write to."""


class Conflict(Exception):
    """A fixed demo id belongs to a different room: nothing is written."""


# --- Target checks (before connecting) -------------------------------------------------


def check_target_url(url: str, expected: Expected) -> None:
    """Raise Refused unless url is exactly the expected local database.

    Messages name the rule, never the URL (it holds the password).
    """
    try:
        parsed = make_url(url)
    except Exception as exc:
        raise Refused("DATABASE_URL is not a valid URL") from exc
    if parsed.drivername != "postgresql+asyncpg":
        raise Refused("DATABASE_URL must use postgresql+asyncpg")
    if "host" in parsed.query or "port" in parsed.query:
        raise Refused("DATABASE_URL must not override the host or port in its query string")
    if parsed.host != expected.host:
        raise Refused(f"DATABASE_URL must name host {expected.host} exactly")
    if parsed.port != expected.port:
        raise Refused(f"DATABASE_URL must name port {expected.port} exactly")
    if parsed.database != expected.database:
        raise Refused(f"DATABASE_URL must name database {expected.database!r} exactly")
    # Defence in depth, with the test-database guard's reading of where asyncpg connects.
    if _endpoints(parsed) != frozenset({(LOOPBACK, expected.port)}):
        raise Refused(f"DATABASE_URL may connect somewhere other than {expected.describe()}")


# --- Server checks (after connecting) --------------------------------------------------


@dataclass(frozen=True)
class ServerState:
    database: str
    version: str
    version_num: int
    revisions: tuple[str, ...]


async def read_server_state(conn: AsyncConnection) -> ServerState:
    database = await conn.scalar(text("SELECT current_database()"))
    version = await conn.scalar(text("SHOW server_version"))
    version_num = int(await conn.scalar(text("SHOW server_version_num")))
    revisions = tuple((await conn.scalars(text("SELECT version_num FROM alembic_version"))).all())
    return ServerState(database, version, version_num, revisions)


def check_server(state: ServerState, expected: Expected) -> None:
    if state.database != expected.database:
        raise Refused(f"connected to database {state.database!r}, not {expected.database!r}")
    if state.version_num // 10000 != expected.server_major:
        raise Refused(f"the server is PostgreSQL {state.version}, not {expected.server_major}")
    if state.revisions != (expected.revision,):
        found = ", ".join(state.revisions) or "none"
        raise Refused(f"Alembic revision is {found}, not exactly {expected.revision}")


# --- Planning ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    room: DemoRoom
    status: str  # "create" | "matches" | "differs" | "conflict"
    detail: str = ""


def _differences(room: DemoRoom, row) -> list[str]:
    fields = []
    if row.id != room.id:
        fields.append("id")
    if row.name != room.name:
        fields.append("name")
    if row.capacity != room.capacity:
        fields.append("capacity")
    if row.description != room.description:
        fields.append("description")
    if sorted(row.amenities) != list(room.amenities):
        fields.append("amenities")
    if row.is_active is not True:
        fields.append("is_active")
    return fields


async def plan(conn: AsyncConnection, rooms: tuple[DemoRoom, ...]) -> list[Outcome]:
    """What each demo room needs, from the rooms that already share its id or its name."""
    outcomes = []
    for room in rooms:
        rows = (
            await conn.execute(
                select(
                    Room.id,
                    Room.name,
                    Room.capacity,
                    Room.description,
                    Room.amenities,
                    Room.is_active,
                ).where(or_(Room.id == room.id, func.lower(Room.name) == room.name.lower()))
            )
        ).all()
        by_id = next((row for row in rows if row.id == room.id), None)
        if by_id is not None and by_id.name.lower() != room.name.lower():
            outcomes.append(Outcome(room, "conflict", "its fixed id belongs to another room"))
        elif not rows:
            outcomes.append(Outcome(room, "create"))
        else:
            # The room exists: by its id (same name), or under another id with its name.
            row = by_id if by_id is not None else rows[0]
            differences = _differences(room, row)
            if differences:
                outcomes.append(Outcome(room, "differs", ", ".join(differences)))
            else:
                outcomes.append(Outcome(room, "matches"))
    return outcomes


# --- Writing -----------------------------------------------------------------------------


async def hq_fingerprint(conn: AsyncConnection) -> str | None:
    """The HQ row exactly as stored, plus xmin, which changes on any write to the row."""
    return await conn.scalar(
        text("SELECT row_to_json(r)::text || ' xmin=' || r.xmin::text FROM rooms r WHERE id = :id"),
        {"id": HQ_ROOM_ID},
    )


async def insert_room(conn: AsyncConnection, room: DemoRoom) -> None:
    """Insert one room, or fail: a row appearing since planning is not overwritten."""
    created = await conn.scalar(
        insert(Room)
        .values(
            id=room.id,
            name=room.name,
            capacity=room.capacity,
            description=room.description,
            amenities=list(room.amenities),
            is_active=True,
        )
        .on_conflict_do_nothing()
        .returning(Room.id)
    )
    if created != room.id:
        raise RuntimeError(f"{room.name} could not be inserted: a matching room appeared meanwhile")


REPORT = {
    "create": "would create",
    "matches": "exists, matches",
    "differs": "exists but differs (left unchanged)",
    "conflict": "CONFLICT (left unchanged)",
}


async def run(
    engine: AsyncEngine,
    *,
    apply: bool,
    expected: Expected = LOCAL,
    rooms: tuple[DemoRoom, ...] = DEMO_ROOMS,
    out: Callable[[str], None] = print,
) -> int:
    """Check the database, plan, and (with apply) insert, all in one transaction."""
    mode = "APPLY" if apply else "DRY RUN (nothing is written)"
    out(f"Seed demo rooms: {mode}")
    out(f"Target: {expected.describe()} (credentials not shown)")
    try:
        async with engine.connect() as conn, conn.begin():
            if not apply:
                await conn.execute(text("SET TRANSACTION READ ONLY"))
            state = await read_server_state(conn)
            check_server(state, expected)
            out(f"  PASS  database {state.database}, PostgreSQL {state.version}")
            out(f"  PASS  Alembic revision {expected.revision}")
            hq_before = await hq_fingerprint(conn)
            if hq_before is None:
                raise Refused(
                    "the HQ room is missing; this database is not as migration 0006 left it"
                )
            # Not by name: it is "HQ Meeting Room" before 0010 and "Classroom" from 0010 on.
            out("  PASS  the HQ room present (never written by this script)")

            outcomes = await plan(conn, rooms)
            for outcome in outcomes:
                line = f"  {outcome.room.name} ({outcome.room.id}): {REPORT[outcome.status]}"
                out(line + (f": {outcome.detail}" if outcome.detail else ""))
            if any(outcome.status == "conflict" for outcome in outcomes):
                raise Conflict
            missing = [outcome.room for outcome in outcomes if outcome.status == "create"]

            if apply:
                for room in missing:
                    await insert_room(conn, room)
                # Verified before the commit: any surprise rolls everything back.
                after = {o.room.id: o.status for o in await plan(conn, rooms)}
                if any(after[room.id] != "matches" for room in missing):
                    raise RuntimeError("a created room did not read back as specified")
                if await hq_fingerprint(conn) != hq_before:
                    raise RuntimeError("the HQ room changed during the run")
    except Refused as refused:
        out(f"STOP  {refused}. Nothing was written.")
        return EXIT_REFUSED
    except Conflict:
        out("STOP  a fixed demo room id is used by a different room. Nothing was written;")
        out("      no room was changed. Resolve it by hand before running again.")
        return EXIT_CONFLICT
    except Exception as exc:  # never the message: driver errors can quote connection details
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        out(f"FAILED  {type(exc).__name__}{f' (SQLSTATE {code})' if code else ''}.")
        out("        The transaction was rolled back: nothing was written.")
        return EXIT_ERROR

    if apply:
        for room in missing:
            out(f"  {room.name}: created")
        out(f"DONE  {len(missing)} room(s) created in one transaction. The HQ room unchanged.")
    elif missing:
        out(
            "DRY RUN  nothing was written. "
            f"Run again with --apply to create {len(missing)} room(s)."
        )
    else:
        out("DRY RUN  nothing to create: every demo room already exists.")
    return EXIT_OK


# --- Entry point -------------------------------------------------------------------------


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Add the demo rooms to the local database (127.0.0.1:5433/booking)."
    )
    parser.add_argument(
        "--apply", action="store_true", help="create missing rooms (default: dry run)"
    )
    return parser.parse_args(argv)


async def _run_local(url: str, apply: bool) -> int:
    engine = create_async_engine(
        url, poolclass=NullPool, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS}
    )
    try:
        return await run(engine, apply=apply, expected=LOCAL)
    finally:
        await engine.dispose()


def load_database_url() -> str:
    from app.config import get_settings

    return get_settings().database_url


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        url = load_database_url()
    except Exception as exc:
        print(f"STOP  the backend settings could not be loaded ({type(exc).__name__}).")
        return EXIT_REFUSED
    try:
        check_target_url(url, LOCAL)
    except Refused as refused:
        print(f"STOP  {refused}. Nothing was done; nothing was connected to.")
        return EXIT_REFUSED
    try:
        return asyncio.run(_run_local(url, args.apply))
    except KeyboardInterrupt:
        print("\nInterrupted. The transaction was not committed: nothing was written.")
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
