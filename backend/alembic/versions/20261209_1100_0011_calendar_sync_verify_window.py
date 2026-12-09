"""calendar_sync.verify_absent_until: check deletions again after an unknown create (F3)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-09 11:00:00

A create whose outcome is unknown (no answer after the request was sent, a 5xx, or a
lease taken over from a process that stopped mid-attempt) may still be committed by
Google after the booking was cancelled and its event deletion found nothing. While
verify_absent_until is in the future, the deletion is repeated at about +2 minutes and
at the end of the window (app.calendar_sync).

* One nullable column, no default: a catalog-only change, no table rewrite. Existing
  rows get NULL (nothing to check).
* ix_calendar_sync_due gains "OR verify_absent_until IS NOT NULL", so the worker's
  claim (which gains a third arm for checks) stays an index scan. The new index is
  built under a temporary name first, so there is never a moment without one, then
  takes the old name. Building it blocks writes to calendar_sync (not reads) for as
  long as it takes: the index covers only the working set, so that is brief.
* Nothing else changes: no row is updated.

Downgrade refuses, changing nothing, while any row has a window open: dropping the
column would forget a check that may still find a late event.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_PREDICATE = "state = 'pending' OR lease_expires_at IS NOT NULL"
NEW_PREDICATE = OLD_PREDICATE + " OR verify_absent_until IS NOT NULL"


def _replace_index(predicate: str) -> None:
    op.create_index(
        "ix_calendar_sync_due_0011",
        "calendar_sync",
        ["next_attempt_at"],
        postgresql_where=sa.text(predicate),
    )
    op.drop_index("ix_calendar_sync_due", table_name="calendar_sync")
    op.execute("ALTER INDEX ix_calendar_sync_due_0011 RENAME TO ix_calendar_sync_due")


def upgrade() -> None:
    op.add_column(
        "calendar_sync",
        sa.Column("verify_absent_until", sa.DateTime(timezone=True), nullable=True),
    )
    _replace_index(NEW_PREDICATE)


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE calendar_sync IN SHARE ROW EXCLUSIVE MODE"))
    open_windows = bind.scalar(
        sa.text("SELECT count(*) FROM calendar_sync WHERE verify_absent_until IS NOT NULL")
    )
    if open_windows:
        raise RuntimeError(
            f"Refusing to downgrade 0011: {open_windows} booking(s) are still being checked "
            "for a late Google Calendar event. Wait until the checks end. Nothing was changed."
        )
    _replace_index(OLD_PREDICATE)
    op.drop_column("calendar_sync", "verify_absent_until")
