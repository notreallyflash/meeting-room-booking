"""rename rooms to the corporate room names, keeping every id and every other field

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09 10:00:00

Renames rooms by their fixed ids, changing only `name`:

    00000000-0000-4000-8000-000000000001  HQ Meeting Room     -> Classroom
    00000000-0000-4000-8000-000000000002  Boardroom           -> Meeting Room
    00000000-0000-4000-8000-000000000003  Collaboration Room  -> Workspace

The HQ room exists wherever 0006 ran. The other two exist only where
scripts/seed_demo_rooms.py inserted them (a local or demo database); where they are
absent there is nothing to rename. ...0004 (Huddle Room) is deliberately not renamed
here: its description ("quick stand-ups and one-to-one conversations") conflicts with
the proposed "Focus Room" (quiet individual work), so that rename waits for a
decision on the room's purpose and description.

Safety, in one transaction:
* rooms and bookings are locked against writes (not reads) for its few milliseconds,
  so a booking made by a still-running app cannot slip between the checksums below.
* Every room it considers is reported on Alembic's log: renamed, absent, already
  named, or carrying another name (left as is).
* Only a row that still has its exact old name is renamed. A row already carrying
  the new name counts as done (running against a database seeded with the new names
  changes nothing). A row with any other name was renamed by someone on purpose and
  is left exactly as it is.
* Refuses, changing nothing, if the HQ room is missing (0006 guarantees it), or if a
  new name is already used by a different room (case-insensitive, as
  uq_rooms_lower_name compares names): that would be a duplicate room name.
* Proves that nothing but names changed: the row count and a checksum of every other
  rooms column (id, capacity, description, amenities, is_active, created_at,
  updated_at), and the row count and a checksum of every bookings row, are taken
  before and after, and the transaction aborts if any differs. No booking is touched:
  bookings refer to rooms by id.

Downgrade restores the old names of rows that still carry the new names (so the
0006 to 0008 downgrade guards, which compare the HQ room with 0006's literal, keep
working). It refuses, changing nothing, if an old name is meanwhile used by a
different room.

The names are literals on purpose; tests/test_room_rename_migration.py asserts that
they equal the application's constants (app/rooms.py).
"""

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# Shown with Alembic's own progress lines (alembic.ini: the "alembic" logger at INFO).
# Room ids and names only: nothing about bookings or people.
log = logging.getLogger("alembic.runtime.migration")

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HQ_ROOM_ID = "00000000-0000-4000-8000-000000000001"
# (id, old name, new name)
RENAMES: tuple[tuple[str, str, str], ...] = (
    (HQ_ROOM_ID, "HQ Meeting Room", "Classroom"),
    ("00000000-0000-4000-8000-000000000002", "Boardroom", "Meeting Room"),
    ("00000000-0000-4000-8000-000000000003", "Collaboration Room", "Workspace"),
)

ROOMS_CHECKSUM = """
    SELECT count(*), md5(coalesce(string_agg(
        concat_ws('|', id, capacity, description, amenities::text, is_active,
                  created_at, updated_at), '#' ORDER BY id), ''))
      FROM rooms
"""
BOOKINGS_CHECKSUM = """
    SELECT count(*), md5(coalesce(string_agg(b::text, '#' ORDER BY b.id), ''))
      FROM bookings AS b
"""


def _checksums(bind: sa.Connection) -> tuple[tuple, tuple]:
    rooms = tuple(bind.execute(sa.text(ROOMS_CHECKSUM)).one())
    bookings = tuple(bind.execute(sa.text(BOOKINGS_CHECKSUM)).one())
    return rooms, bookings


def _rename(pairs: Sequence[tuple[str, str, str]], *, must_have_hq: bool) -> None:
    """For each (id, from, to): rename the row if it is still called `from`."""
    bind = op.get_bind()
    # Nothing else may rename or add rooms while this runs (an admin endpoint, a seed),
    # and no booking may be written between the two checksums: the app can still be
    # serving while migrations run (Render's pre-deploy step). Reads are not blocked,
    # and both locks last only as long as this transaction (milliseconds).
    bind.execute(sa.text("LOCK TABLE rooms IN SHARE ROW EXCLUSIVE MODE"))
    bind.execute(sa.text("LOCK TABLE bookings IN SHARE MODE"))
    if must_have_hq:
        hq = bind.execute(
            sa.text("SELECT 1 FROM rooms WHERE id = CAST(:id AS uuid)"), {"id": HQ_ROOM_ID}
        ).first()
        if hq is None:
            raise RuntimeError("Refusing to migrate 0010: the HQ room (0006) is missing.")
    due = []
    for room_id, from_name, to_name in pairs:
        current = bind.execute(
            sa.text("SELECT name FROM rooms WHERE id = CAST(:id AS uuid)"), {"id": room_id}
        ).scalar()
        if current != from_name:
            # Absent here, already renamed, or renamed by someone on purpose: left alone,
            # but said, so the operator sees what happened to every room.
            reason = (
                "absent"
                if current is None
                else "already named"
                if current == to_name
                else "has another name; left as is"
            )
            log.info("0010: room %s (%r -> %r): %s", room_id, from_name, to_name, reason)
            continue
        log.info("0010: room %s: %r -> %r", room_id, from_name, to_name)
        due.append((room_id, from_name, to_name))
        taken = bind.execute(
            sa.text(
                "SELECT id::text FROM rooms WHERE lower(name) = lower(:name)"
                " AND id <> CAST(:id AS uuid)"
            ),
            {"name": to_name, "id": room_id},
        ).first()
        if taken is not None:
            raise RuntimeError(
                f"Refusing to migrate 0010: the name {to_name!r} is already used by room "
                f"{taken[0]}, so room {room_id} cannot take it. Nothing was changed."
            )
    before = _checksums(bind)
    for room_id, from_name, to_name in due:
        bind.execute(
            sa.text("UPDATE rooms SET name = :to WHERE id = CAST(:id AS uuid) AND name = :from"),
            {"to": to_name, "id": room_id, "from": from_name},
        )
    after = _checksums(bind)
    if before != after:
        raise RuntimeError(
            "Refusing to migrate 0010: something other than room names changed. "
            "Nothing was changed."
        )


def upgrade() -> None:
    _rename(RENAMES, must_have_hq=True)


def downgrade() -> None:
    _rename([(room_id, new, old) for room_id, old, new in RENAMES], must_have_hq=False)
