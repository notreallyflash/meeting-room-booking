"""Office Administrator: employees.role, admin cancellations, and the admin audit trail

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-09 12:00:00

* employees.role: 'employee' or 'admin', NOT NULL DEFAULT 'employee'. A constant
  default is catalog-only (no table rewrite): every existing employee, and every one
  registration creates later, is an ordinary employee. Only the owner grants 'admin':
  locally with scripts/admin_role.py, on Neon with the SQL in DEPLOYMENT.md, section 12.
  No API route can.
* bookings.cancelled_by and bookings.cancel_reason: set together, and only on a
  cancelled booking, when an admin cancelled it on the booker's behalf. NULL for every
  existing row and for an employee's own cancellation.
* admin_audit: one row per privileged action (room created, edited, deactivated or
  activated; booking cancelled on behalf; role granted or revoked): who, what, which
  record, when, why and the changed values. Append-only for the application: a trigger
  refuses UPDATE and DELETE of any row. It does not stop the table's owner (the
  database role the app uses) from TRUNCATE or from dropping the trigger; that needs
  separate database roles (README, "Database roles and privileges").
  actor_id is NULL only for role changes made by the operator tool, which must give a
  reason.

The foreign key and CHECK on bookings are added NOT VALID and validated straight
after, in the same transaction: the ACCESS EXCLUSIVE lock taken by ADD CONSTRAINT is
held until the migration commits, so bookings are blocked for the (short, at pilot
size) duration of the migration. Run it with the service idle (DEPLOYMENT.md, section 5).

Downgrade refuses, changing nothing, while it would lose data: any admin, any admin
cancellation, or any audit row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIONS = (
    "room.create",
    "room.update",
    "room.deactivate",
    "room.activate",
    "booking.cancel",
    "role.grant",
    "role.revoke",
)
REASON_MAX_LENGTH = 300

IMMUTABLE_FUNCTION = """
CREATE FUNCTION admin_audit_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'admin_audit is append-only: % is not allowed', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$
"""


def upgrade() -> None:
    op.add_column(
        "employees",
        sa.Column("role", sa.Text(), server_default=sa.text("'employee'"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_employees_role_valid"), "employees", "role IN ('employee', 'admin')"
    )

    op.add_column("bookings", sa.Column("cancelled_by", sa.UUID(), nullable=True))
    op.add_column("bookings", sa.Column("cancel_reason", sa.Text(), nullable=True))
    op.execute(
        "ALTER TABLE bookings ADD CONSTRAINT fk_bookings_cancelled_by_employees"
        " FOREIGN KEY (cancelled_by) REFERENCES employees (id) ON DELETE RESTRICT NOT VALID"
    )
    op.execute("ALTER TABLE bookings VALIDATE CONSTRAINT fk_bookings_cancelled_by_employees")
    op.execute(
        "ALTER TABLE bookings ADD CONSTRAINT ck_bookings_admin_cancellation_valid CHECK ("
        "(cancelled_by IS NULL AND cancel_reason IS NULL) OR (status = 'cancelled'"
        " AND cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL"
        f" AND char_length(btrim(cancel_reason)) BETWEEN 3 AND {REASON_MAX_LENGTH})"
        ") NOT VALID"
    )
    op.execute("ALTER TABLE bookings VALIDATE CONSTRAINT ck_bookings_admin_cancellation_valid")

    actions = ", ".join(f"'{action}'" for action in ACTIONS)
    op.create_table(
        "admin_audit",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(f"action IN ({actions})", name=op.f("ck_admin_audit_action_valid")),
        sa.CheckConstraint(
            "target_type IN ('room', 'booking', 'employee')",
            name=op.f("ck_admin_audit_target_type_valid"),
        ),
        sa.CheckConstraint(
            f"reason IS NULL OR char_length(reason) <= {REASON_MAX_LENGTH}",
            name=op.f("ck_admin_audit_reason_length"),
        ),
        sa.CheckConstraint(
            "actor_id IS NOT NULL OR (action IN ('role.grant', 'role.revoke')"
            " AND reason IS NOT NULL)",
            name=op.f("ck_admin_audit_actor_present"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(detail) = 'object'", name=op.f("ck_admin_audit_detail_object")
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["employees.id"],
            name=op.f("fk_admin_audit_actor_id_employees"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin_audit")),
    )
    op.create_index("ix_admin_audit_created_at", "admin_audit", ["created_at"])
    op.create_index("ix_admin_audit_target", "admin_audit", ["target_type", "target_id"])
    op.execute(IMMUTABLE_FUNCTION)
    op.execute(
        "CREATE TRIGGER admin_audit_append_only BEFORE UPDATE OR DELETE ON admin_audit"
        " FOR EACH ROW EXECUTE FUNCTION admin_audit_append_only()"
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE employees, bookings, admin_audit IN SHARE MODE"))
    admins = bind.scalar(sa.text("SELECT count(*) FROM employees WHERE role <> 'employee'"))
    cancellations = bind.scalar(
        sa.text("SELECT count(*) FROM bookings WHERE cancelled_by IS NOT NULL")
    )
    audit = bind.scalar(sa.text("SELECT count(*) FROM admin_audit"))
    if admins or cancellations or audit:
        raise RuntimeError(
            "Refusing to downgrade 0012: it would lose "
            f"{admins} admin role assignment(s), {cancellations} admin cancellation "
            f"record(s) and {audit} audit row(s). Nothing was changed."
        )
    op.execute("DROP TRIGGER admin_audit_append_only ON admin_audit")
    op.execute("DROP FUNCTION admin_audit_append_only()")
    op.drop_index("ix_admin_audit_target", table_name="admin_audit")
    op.drop_index("ix_admin_audit_created_at", table_name="admin_audit")
    op.drop_table("admin_audit")
    op.drop_constraint(op.f("ck_bookings_admin_cancellation_valid"), "bookings", type_="check")
    op.drop_constraint(op.f("fk_bookings_cancelled_by_employees"), "bookings", type_="foreignkey")
    op.drop_column("bookings", "cancel_reason")
    op.drop_column("bookings", "cancelled_by")
    op.drop_constraint(op.f("ck_employees_role_valid"), "employees", type_="check")
    op.drop_column("employees", "role")
