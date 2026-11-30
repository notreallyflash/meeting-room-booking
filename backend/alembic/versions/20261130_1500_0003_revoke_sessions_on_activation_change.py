"""revoke sessions when an employee is deactivated or reactivated

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30 15:00:00

Employees are deactivated by setting employees.is_active directly in the
database, so the database itself deletes their sessions. This also covers
reactivation: no session from before (or during) the inactive period survives.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION revoke_sessions_on_activation_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM auth_sessions WHERE employee_id = NEW.id;
            RETURN NULL;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_employees_revoke_sessions_on_activation_change
        AFTER UPDATE OF is_active ON employees
        FOR EACH ROW
        WHEN (OLD.is_active IS DISTINCT FROM NEW.is_active)
        EXECUTE FUNCTION revoke_sessions_on_activation_change()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_employees_revoke_sessions_on_activation_change ON employees")
    op.execute("DROP FUNCTION revoke_sessions_on_activation_change()")
