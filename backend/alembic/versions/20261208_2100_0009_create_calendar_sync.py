"""create calendar_sync: where each booking's Google Calendar event stands (G1.5)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08 21:00:00

Adds one table and changes nothing else: bookings, rooms and every existing row stay
as they are. Bookings made before this revision have no calendar_sync row; the API
treats a missing row as "nothing known" and creates one on the next cancel or manual
retry (app.calendar_sync).

Downgrade refuses, changing nothing, while any row still has work to do (state
pending or failed): dropping the table would forget that a cancelled booking's event
must still be deleted, or that a booking's event was never created. Once every row is
synced, the table can go; the events in Google are untouched either way.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "calendar_sync",
        sa.Column("booking_id", sa.UUID(), nullable=False),
        sa.Column("desired", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("lease_token", sa.UUID(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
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
            "desired IN ('present', 'absent')", name=op.f("ck_calendar_sync_desired_valid")
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'synced', 'failed')", name=op.f("ck_calendar_sync_state_valid")
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_calendar_sync_revision_positive")),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_calendar_sync_attempts_not_negative")),
        sa.CheckConstraint(
            "(lease_token IS NULL) = (lease_expires_at IS NULL)",
            name=op.f("ck_calendar_sync_lease_complete"),
        ),
        sa.CheckConstraint(
            "last_error IS NULL OR char_length(last_error) <= 300",
            name=op.f("ck_calendar_sync_last_error_length"),
        ),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name=op.f("fk_calendar_sync_booking_id_bookings"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("booking_id", name=op.f("pk_calendar_sync")),
    )
    # The worker's claim (app.calendar_sync._CLAIM_DUE) looks for pending rows that are
    # due OR rows whose lease expired, in any state. The predicate covers both, so the
    # index holds only the small working set (synced and failed rows without a lease
    # are left out) and is read in next_attempt_at order, stopping at the batch limit.
    op.create_index(
        "ix_calendar_sync_due",
        "calendar_sync",
        ["next_attempt_at"],
        unique=False,
        postgresql_where=sa.text("state = 'pending' OR lease_expires_at IS NOT NULL"),
    )


def downgrade() -> None:
    unfinished = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM calendar_sync WHERE state <> 'synced'"))
        .scalar_one()
    )
    if unfinished:
        raise RuntimeError(
            f"Refusing to downgrade 0009: {unfinished} booking(s) still have Google Calendar "
            "work pending or failed. Let them sync (or retry them) first; dropping the table "
            "would forget events that still need creating or deleting."
        )
    op.drop_index("ix_calendar_sync_due", table_name="calendar_sync")
    op.drop_table("calendar_sync")
