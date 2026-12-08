"""add bookings.room_id and bookings.attendee_count, keeping every booking unchanged

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04 10:20:00

room_id is added with a constant default (the HQ room). From PostgreSQL 11 on, that
default is stored once in the catalog: existing rows take it without being rewritten
or updated, so no title, time, status, created_at or updated_at changes (bookings has
no triggers, and updated_at is maintained only by the ORM). Every existing booking,
confirmed or cancelled, belongs to the HQ room. The default stays, so code that does
not know about rooms (V1) keeps working.

attendee_count is added as NULL ("unknown") for every existing booking. Nothing is
backfilled or guessed.

The migration proves it: the row count and a checksum of every original column are
taken before and after, and the transaction aborts if they differ.

Downgrade refuses, changing nothing, when it would lose data: a room other than the
HQ room, a booking in another room (cancelled ones included), or any recorded
attendee count.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HQ_ROOM_ID = "00000000-0000-4000-8000-000000000001"

# Every column bookings had at revision 0006, in table order. A test asserts this list
# equals the table's actual columns at that revision.
ORIGINAL_COLUMNS = (
    "id",
    "employee_id",
    "title",
    "description",
    "start_at",
    "end_at",
    "status",
    "created_at",
    "updated_at",
)

# Each row's text form keeps NULL distinct from an empty string, and rows are taken in
# id order, so the digest changes if any value in any original column changes.
CHECKSUM = sa.text(
    "SELECT count(*), md5(coalesce(string_agg(ROW("
    + ", ".join(ORIGINAL_COLUMNS)
    + ")::text, E'\\n' ORDER BY id), '')) FROM bookings"
)


def _checksum() -> tuple[int, str]:
    count, digest = op.get_bind().execute(CHECKSUM).one()
    return int(count), str(digest)


def upgrade() -> None:
    before = _checksum()

    op.execute(
        sa.text(
            f"ALTER TABLE bookings ADD COLUMN room_id uuid NOT NULL DEFAULT '{HQ_ROOM_ID}'::uuid"
        )
    )
    op.add_column("bookings", sa.Column("attendee_count", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_bookings_attendee_count_valid"),
        "bookings",
        "attendee_count IS NULL OR attendee_count BETWEEN 1 AND 500",
    )
    # Added NOT VALID, then validated: every existing row is still checked. This gains no
    # weaker lock here: Alembic runs the whole upgrade in one transaction, which already
    # holds the ACCESS EXCLUSIVE lock that ADD COLUMN took on bookings.
    op.execute(
        sa.text(
            "ALTER TABLE bookings ADD CONSTRAINT fk_bookings_room_id_rooms"
            " FOREIGN KEY (room_id) REFERENCES rooms (id) ON DELETE RESTRICT NOT VALID"
        )
    )
    op.execute(sa.text("ALTER TABLE bookings VALIDATE CONSTRAINT fk_bookings_room_id_rooms"))
    op.create_index("ix_bookings_room_id_start_at", "bookings", ["room_id", "start_at"])

    after = _checksum()
    if after != before:
        raise RuntimeError(
            "Migration 0007 aborted: the existing bookings' original columns changed "
            f"({before[0]} rows before, {after[0]} after). Nothing was changed."
        )


def downgrade() -> None:
    bind = op.get_bind()
    other_rooms = bind.execute(
        sa.text("SELECT count(*) FROM rooms WHERE id <> CAST(:id AS uuid)"), {"id": HQ_ROOM_ID}
    ).scalar_one()
    elsewhere = bind.execute(
        sa.text("SELECT count(*) FROM bookings WHERE room_id <> CAST(:id AS uuid)"),
        {"id": HQ_ROOM_ID},
    ).scalar_one()
    counted = bind.execute(
        sa.text("SELECT count(*) FROM bookings WHERE attendee_count IS NOT NULL")
    ).scalar_one()
    if other_rooms or elsewhere:
        raise RuntimeError(
            "Refusing to downgrade 0007: rooms other than the HQ room exist, or bookings "
            "belong to them; dropping bookings.room_id would lose those assignments. "
            "Nothing was changed. Use a code-only rollback (docs/V2_SPEC.md, B.2)."
        )
    if counted:
        raise RuntimeError(
            "Refusing to downgrade 0007: bookings have recorded attendee counts, which "
            "dropping bookings.attendee_count would lose. Nothing was changed. Use a "
            "code-only rollback (docs/V2_SPEC.md, B.2)."
        )
    op.drop_index("ix_bookings_room_id_start_at", table_name="bookings")
    op.drop_constraint("fk_bookings_room_id_rooms", "bookings", type_="foreignkey")
    op.drop_constraint(op.f("ck_bookings_attendee_count_valid"), "bookings", type_="check")
    op.drop_column("bookings", "attendee_count")
    op.drop_column("bookings", "room_id")
