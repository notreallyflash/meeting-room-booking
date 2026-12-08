"""replace the global overlap constraint with a room-scoped one

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04 10:30:00

Upgrade first checks that no two confirmed bookings in the same room overlap, then
adds ex_bookings_room_no_overlap BEFORE dropping ex_bookings_no_overlap, so there is
never a moment without protection. With one room the two are equivalent.

Downgrade refuses, changing nothing, if the global constraint could not hold
(confirmed bookings overlapping across rooms) or if multi-room data exists (a room
other than the HQ room, or a booking in one). After that, rollback is code-only
(docs/V2_SPEC.md, B.2).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HQ_ROOM_ID = "00000000-0000-4000-8000-000000000001"
RANGE = "tstzrange(start_at, end_at, '[)')"

OVERLAPPING_PAIRS = (
    "SELECT count(*) FROM bookings a JOIN bookings b ON a.id < b.id"
    " AND a.status = 'confirmed' AND b.status = 'confirmed'"
    " AND tstzrange(a.start_at, a.end_at, '[)') && tstzrange(b.start_at, b.end_at, '[)')"
)


def upgrade() -> None:
    same_room = (
        op.get_bind()
        .execute(sa.text(OVERLAPPING_PAIRS + " AND a.room_id = b.room_id"))
        .scalar_one()
    )
    if same_room:
        raise RuntimeError(
            f"Migration 0008 aborted: {same_room} pair(s) of confirmed bookings overlap in "
            "the same room. Nothing was changed."
        )
    op.execute(
        sa.text(
            "ALTER TABLE bookings ADD CONSTRAINT ex_bookings_room_no_overlap"
            f" EXCLUDE USING gist (room_id WITH =, {RANGE} WITH &&)"
            " WHERE (status = 'confirmed')"
        )
    )
    op.execute(sa.text("ALTER TABLE bookings DROP CONSTRAINT ex_bookings_no_overlap"))


def downgrade() -> None:
    bind = op.get_bind()
    across_rooms = bind.execute(sa.text(OVERLAPPING_PAIRS)).scalar_one()
    if across_rooms:
        raise RuntimeError(
            f"Refusing to downgrade 0008: {across_rooms} pair(s) of confirmed bookings in "
            "different rooms overlap, so the global constraint cannot be restored. Nothing "
            "was changed. Use a code-only rollback (docs/V2_SPEC.md, B.2)."
        )
    multi_room = bind.execute(
        sa.text(
            "SELECT (SELECT count(*) FROM rooms WHERE id <> CAST(:id AS uuid))"
            " + (SELECT count(*) FROM bookings WHERE room_id <> CAST(:id AS uuid))"
        ),
        {"id": HQ_ROOM_ID},
    ).scalar_one()
    if multi_room:
        raise RuntimeError(
            "Refusing to downgrade 0008: rooms other than the HQ room exist, or bookings "
            "belong to them. Nothing was changed. Use a code-only rollback "
            "(docs/V2_SPEC.md, B.2)."
        )
    op.execute(
        sa.text(
            "ALTER TABLE bookings ADD CONSTRAINT ex_bookings_no_overlap"
            f" EXCLUDE USING gist ({RANGE} WITH &&) WHERE (status = 'confirmed')"
        )
    )
    op.execute(sa.text("ALTER TABLE bookings DROP CONSTRAINT ex_bookings_room_no_overlap"))
