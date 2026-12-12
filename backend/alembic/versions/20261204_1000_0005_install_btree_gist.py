"""install btree_gist, only if absent, and remember that this migration installed it

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04 10:00:00

The room-scoped overlap constraint (0008) compares room_id with = inside a GiST
index, which needs btree_gist. It is a trusted extension, so a role with CREATE on
the database may install it (verified for production: docs/V2_SPEC.md, A.4).

Downgrade never removes an extension this migration did not create: an extension
installed by 0005 carries the comment MARKER, and only then is it dropped, with
RESTRICT (never CASCADE), so anything else depending on it makes the downgrade fail
instead of removing that object.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXTENSION = "btree_gist"
MARKER = "mrb:created-by-0005"


def _installed_comment() -> tuple[bool, str | None]:
    """(installed?, its comment) for btree_gist in this database."""
    row = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT obj_description(e.oid, 'pg_extension') FROM pg_extension e"
                " WHERE e.extname = :name"
            ),
            {"name": EXTENSION},
        )
        .first()
    )
    return (row is not None, row[0] if row is not None else None)


def upgrade() -> None:
    installed, _ = _installed_comment()
    if installed:
        return  # someone else's: used as is, never claimed
    op.execute(sa.text(f"CREATE EXTENSION {EXTENSION} WITH SCHEMA public"))
    op.execute(sa.text(f"COMMENT ON EXTENSION {EXTENSION} IS '{MARKER}'"))


def downgrade() -> None:
    installed, comment = _installed_comment()
    if installed and comment == MARKER:
        op.execute(sa.text(f"DROP EXTENSION {EXTENSION} RESTRICT"))
