"""Meeting Workspace: private notes, agenda, decisions and action items of a booking

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-31 21:00:00

Two new tables; no existing table, row or constraint is changed.

* meeting_workspaces: at most one row per booking (the booking's id is the primary
  key), holding the notes and the number of times they were saved. The application
  creates the row on the first write, never on a read.
* meeting_items: the agenda items, decisions and action items of a workspace, told
  apart by kind. CHECK constraints keep an assignee and a due date to action items,
  keep each kind to its own states, and keep done_at set exactly while state is 'done'.

Both foreign keys to a parent are RESTRICT: a booking is never deleted (it is
cancelled), and an employee is deactivated, never deleted.

Only CREATE TABLE and CREATE INDEX on new, empty tables. The foreign keys take a brief
SHARE ROW EXCLUSIVE lock on bookings and employees; nothing is rewritten or scanned.
Run it with the service idle, like every migration (DEPLOYMENT.md, section 5).

Number: FS-7 Stage B was also sketched against 0013. This migration took the number
first; that work, if it is built, takes the next free one.

Downgrade refuses, changing nothing, while either table holds a row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOTES_MAX_LENGTH = 20_000
ITEM_TEXT_MAX_LENGTH = 500


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)
        for name in ("created_at", "updated_at")
    ]


def upgrade() -> None:
    op.create_table(
        "meeting_workspaces",
        sa.Column("booking_id", sa.UUID(), nullable=False),
        sa.Column("notes", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("notes_saved_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            f"char_length(notes) <= {NOTES_MAX_LENGTH}",
            name=op.f("ck_meeting_workspaces_notes_length"),
        ),
        sa.CheckConstraint("version >= 0", name=op.f("ck_meeting_workspaces_version_valid")),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name=op.f("fk_meeting_workspaces_booking_id_bookings"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("booking_id", name=op.f("pk_meeting_workspaces")),
    )
    op.create_table(
        "meeting_items",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("booking_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default=sa.text("'open'"), nullable=False),
        sa.Column("assignee_id", sa.UUID(), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "kind IN ('agenda', 'decision', 'action')", name=op.f("ck_meeting_items_kind_valid")
        ),
        sa.CheckConstraint(
            f"char_length(btrim(text)) BETWEEN 1 AND {ITEM_TEXT_MAX_LENGTH}",
            name=op.f("ck_meeting_items_text_not_blank"),
        ),
        sa.CheckConstraint(
            "(kind = 'agenda' AND state IN ('open', 'done'))"
            " OR (kind = 'decision' AND state = 'open')"
            " OR (kind = 'action' AND state IN ('open', 'done', 'dropped'))",
            name=op.f("ck_meeting_items_state_valid"),
        ),
        sa.CheckConstraint(
            "kind = 'action' OR (assignee_id IS NULL AND due_on IS NULL)",
            name=op.f("ck_meeting_items_action_fields_only_on_actions"),
        ),
        sa.CheckConstraint(
            "(state = 'done') = (done_at IS NOT NULL)",
            name=op.f("ck_meeting_items_done_at_matches_state"),
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_meeting_items_position_valid")),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["meeting_workspaces.booking_id"],
            name=op.f("fk_meeting_items_booking_id_meeting_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assignee_id"],
            ["employees.id"],
            name=op.f("fk_meeting_items_assignee_id_employees"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_meeting_items")),
    )
    op.create_index(
        "ix_meeting_items_booking_kind_position",
        "meeting_items",
        ["booking_id", "kind", "position"],
    )
    op.create_index(
        "ix_meeting_items_assignee_id",
        "meeting_items",
        ["assignee_id"],
        postgresql_where=sa.text("assignee_id IS NOT NULL"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE meeting_workspaces, meeting_items IN SHARE MODE"))
    workspaces = bind.scalar(sa.text("SELECT count(*) FROM meeting_workspaces"))
    items = bind.scalar(sa.text("SELECT count(*) FROM meeting_items"))
    if workspaces or items:
        raise RuntimeError(
            "Refusing to downgrade 0013: it would lose "
            f"{workspaces} meeting workspace(s) and {items} item(s). Nothing was changed."
        )
    op.drop_index("ix_meeting_items_assignee_id", table_name="meeting_items")
    op.drop_index("ix_meeting_items_booking_kind_position", table_name="meeting_items")
    op.drop_table("meeting_items")
    op.drop_table("meeting_workspaces")
