"""create rooms, with the HQ room every V1 booking belongs to

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04 10:10:00

The HQ room is inserted with a fixed id and the production ROOM_NAME at the time this
migration was written (render.yaml: "HQ Meeting Room"). Migrations never read
application settings. Its capacity is NULL ("unknown"): V1 never stored one, and none
is invented. ck_rooms_capacity_valid allows NULL for this one row only; an admin must
set the real capacity before the room is offered by the V2 booking modal or finder.

Room names are stored trimmed (ck_rooms_name_trimmed), so uq_rooms_lower_name cannot
be side-stepped with surrounding spaces; it compares names ignoring case.

Amenities are validated by containment in a fixed whitelist: a CHECK constraint
cannot use a subquery (docs/V2_SPEC.md, B.1).

The values below are literals on purpose; tests/test_room_migrations.py asserts that
they equal the application's constants in app/rooms.py.

Downgrade refuses, changing nothing, if dropping the table would lose data: any room
other than the HQ room, or any change to a field this migration inserted for it
(name, capacity, description, amenities, is_active).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HQ_ROOM_ID = "00000000-0000-4000-8000-000000000001"
HQ_ROOM_NAME = "HQ Meeting Room"
AMENITY_CODES = ("display", "video_conferencing", "whiteboard", "speakerphone", "wheelchair_access")
AMENITY_ARRAY = ", ".join(f"'{code}'" for code in AMENITY_CODES)


def upgrade() -> None:
    op.create_table(
        "rooms",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "amenities",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(btrim(name)) BETWEEN 1 AND 100", name=op.f("ck_rooms_name_not_blank")
        ),
        sa.CheckConstraint("name = btrim(name)", name=op.f("ck_rooms_name_trimmed")),
        sa.CheckConstraint(
            "(capacity IS NOT NULL AND capacity BETWEEN 1 AND 500)"
            f" OR (capacity IS NULL AND id = '{HQ_ROOM_ID}')",
            name=op.f("ck_rooms_capacity_valid"),
        ),
        sa.CheckConstraint(
            "description IS NULL OR char_length(description) <= 1000",
            name=op.f("ck_rooms_description_length"),
        ),
        sa.CheckConstraint(
            f"amenities <@ ARRAY[{AMENITY_ARRAY}]::text[]"
            " AND cardinality(amenities) <= 20"
            " AND coalesce(array_ndims(amenities), 1) = 1",
            name=op.f("ck_rooms_amenities_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rooms")),
    )
    op.create_index("uq_rooms_lower_name", "rooms", [sa.text("lower(name)")], unique=True)
    op.create_index("ix_rooms_amenities", "rooms", ["amenities"], postgresql_using="gin")
    op.execute(
        sa.text(
            "INSERT INTO rooms (id, name, capacity, description, amenities, is_active)"
            " VALUES (CAST(:id AS uuid), :name, NULL, NULL, '{}', true)"
        ).bindparams(id=HQ_ROOM_ID, name=HQ_ROOM_NAME)
    )


def downgrade() -> None:
    changed = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT count(*) FROM rooms"
                " WHERE id <> CAST(:id AS uuid)"
                " OR (name, capacity, description, amenities, is_active)"
                " IS DISTINCT FROM (CAST(:name AS text), NULL::integer, NULL::text,"
                " '{}'::text[], true)"
            ),
            {"id": HQ_ROOM_ID, "name": HQ_ROOM_NAME},
        )
        .scalar_one()
    )
    if changed:
        raise RuntimeError(
            "Refusing to downgrade 0006: the rooms table holds data that dropping it would "
            "lose (another room, or an edited HQ room name, capacity, description, "
            "amenities or active flag). Nothing was changed. Use a code-only rollback "
            "(docs/V2_SPEC.md, B.2)."
        )
    op.drop_index("ix_rooms_amenities", table_name="rooms", postgresql_using="gin")
    op.drop_index("uq_rooms_lower_name", table_name="rooms")
    op.drop_table("rooms")
