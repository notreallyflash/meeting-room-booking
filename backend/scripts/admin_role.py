"""Grant or revoke the Office Administrator role. Owner's operator tool; local databases only.

    cd backend
    .venv\\Scripts\\python scripts\\admin_role.py grant  --email a@b.c --reason "..."   # dry run
    .venv\\Scripts\\python scripts\\admin_role.py grant  --email a@b.c --reason "..." --apply
    .venv\\Scripts\\python scripts\\admin_role.py revoke --email a@b.c --reason "..." --apply

This is the only way an employee becomes an admin: no API route, registration field,
default account or setting can do it. The person first registers (or is created) as an
ordinary employee with their own password; this script never sees or sets a password.

What it does
* Finds the account by its email (stored lowercase, unique): exactly one row, or it
  stops. Locks that row (FOR UPDATE), checks it (grant: it must be active and not
  already an admin; revoke: it must be an admin), changes employees.role, and inserts
  one admin_audit row (action role.grant or role.revoke, actor NULL = this tool, the
  reason, the old and new role), all in one transaction: both or neither.
* The change takes effect at that account's next request (the role is read from the
  database on every request; nothing is cached in sessions).
* Dry run by default: a read-only transaction that shows what would change.

Which database: as scripts/calendar_sync_retry.py, the app's own DATABASE_URL, only
postgresql+asyncpg on this machine (loopback), never port 5432. Neon is refused: on
production, the owner runs the reviewed SQL in DEPLOYMENT.md ("Office Administrators")
instead. The Alembic revision must be 0012 or 0013 (the role column and audit table; 0013 adds the
meeting workspace tables and changes neither).

Output: the account's id, name and the change. Never the URL or credentials.
Exit status: 0 done (or dry run with a change to make), 1 nothing to change, 2 refused,
3 error (rolled back), 130 interrupted.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from calendar_sync_retry import (  # noqa: E402
    CONNECT_TIMEOUT_SECONDS,
    EXIT_ERROR,
    EXIT_INTERRUPTED,
    EXIT_NOTHING,
    EXIT_OK,
    EXIT_REFUSED,
    Refused,
    check_target_url,
    load_database_url,
)
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

# 0013 (meeting workspaces) adds two tables and leaves employees and admin_audit as they were.
KNOWN_REVISIONS = ("0012", "0013")
REASON_MIN, REASON_MAX = 3, 300
TOOL = "scripts/admin_role.py"


async def run(
    engine: AsyncEngine,
    *,
    action: str,
    email: str,
    reason: str,
    apply: bool,
    out: Callable[[str], None] = print,
) -> int:
    granting = action == "grant"
    new_role = "admin" if granting else "employee"
    out(f"admin role {action}: {'APPLY' if apply else 'DRY RUN (nothing is written)'}")
    try:
        async with engine.connect() as conn, conn.begin():
            if not apply:
                await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            await conn.execute(text("SET LOCAL statement_timeout = '30s'"))
            revision = await conn.scalar(
                text(
                    "SELECT CASE WHEN to_regclass('public.alembic_version') IS NULL THEN NULL"
                    " ELSE (SELECT string_agg(version_num, ',') FROM alembic_version) END"
                )
            )
            if revision not in KNOWN_REVISIONS:
                raise Refused(
                    f"Alembic revision is {revision or 'none'}, not one of "
                    f"{', '.join(KNOWN_REVISIONS)}"
                )
            lock = " FOR UPDATE" if apply else ""
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, full_name, role, is_active FROM employees"
                        f" WHERE email = lower(:email){lock}"
                    ),
                    {"email": email.strip()},
                )
            ).all()
            if len(rows) != 1:  # email is unique: 0 here, never 2
                raise Refused("no employee has that email address")
            employee = rows[0]
            out(f"  account {employee.id}: {employee.full_name} (role {employee.role})")
            if granting and not employee.is_active:
                raise Refused("that account is deactivated; reactivate it first")
            if employee.role == new_role:
                out(f"NOTHING TO DO  the account's role is already {new_role}.")
                return EXIT_NOTHING
            if apply:
                changed = await conn.execute(
                    text(
                        "UPDATE employees SET role = :role, updated_at = now()"
                        " WHERE id = :id AND role = :old"
                    ),
                    {"role": new_role, "id": employee.id, "old": employee.role},
                )
                if changed.rowcount != 1:
                    raise RuntimeError("the role changed meanwhile")
                await conn.execute(
                    text(
                        "INSERT INTO admin_audit (actor_id, action, target_type, target_id,"
                        " reason, detail) VALUES (NULL, :action, 'employee', :id, :reason,"
                        " jsonb_build_object('role', jsonb_build_object('from', CAST(:old AS text),"
                        " 'to', CAST(:role AS text)), 'by', CAST(:tool AS text)))"
                    ),
                    {
                        "action": f"role.{action}",
                        "id": employee.id,
                        "reason": reason,
                        "old": employee.role,
                        "role": new_role,
                        "tool": TOOL,
                    },
                )
    except Refused as refused:
        out(f"STOP  {refused}. Nothing was written.")
        return EXIT_REFUSED
    except Exception as exc:  # never the message: driver errors can quote connection details
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        out(f"FAILED  {type(exc).__name__}{f' (SQLSTATE {code})' if code else ''}.")
        out("        The transaction was rolled back: nothing was written.")
        return EXIT_ERROR
    if apply:
        out(f"DONE  role {employee.role} -> {new_role}, with one audit entry.")
    else:
        out(f"DRY RUN  would change role {employee.role} -> {new_role}. Add --apply.")
    return EXIT_OK


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Grant or revoke the Office Administrator role (local databases only; "
        "dry run unless --apply)."
    )
    parser.add_argument("action", choices=("grant", "revoke"))
    parser.add_argument("--email", required=True, help="the account's email address")
    parser.add_argument(
        "--reason", required=True, help=f"why ({REASON_MIN}-{REASON_MAX} characters; audited)"
    )
    parser.add_argument("--apply", action="store_true", help="make the change (default: dry run)")
    args = parser.parse_args(argv)
    args.reason = args.reason.strip()
    if not REASON_MIN <= len(args.reason) <= REASON_MAX:
        parser.error(f"--reason must be {REASON_MIN} to {REASON_MAX} characters")
    if "\x00" in args.reason or "\x00" in args.email:
        parser.error("NUL characters are not allowed")
    return args


async def _run_local(url: str, args: argparse.Namespace) -> int:
    engine = create_async_engine(
        url, poolclass=NullPool, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS}
    )
    try:
        return await run(
            engine, action=args.action, email=args.email, reason=args.reason, apply=args.apply
        )
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        url = load_database_url()
    except Exception as exc:
        print(f"STOP  the backend settings could not be loaded ({type(exc).__name__}).")
        return EXIT_REFUSED
    try:
        check_target_url(url)
    except Refused as refused:
        print(f"STOP  {refused}. Nothing was done; nothing was connected to.")
        return EXIT_REFUSED
    try:
        return asyncio.run(_run_local(url, args))
    except KeyboardInterrupt:
        print("\nInterrupted. The transaction was not committed: nothing was written.")
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
