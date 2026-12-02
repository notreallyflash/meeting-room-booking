"""Create the three approved demo employees on Neon, each with its own password.

Run in your own PowerShell window:

    cd C:\\Users\\HP\\meeting-room-booking\\backend
    .venv\\Scripts\\python scripts\\seed_neon.py

Accounts are created by the project's own app.seed.seed_employees(), so names,
emails and Argon2id hashes are exactly what `python -m app.seed` would store.

Credentials
* The Neon URL and the passwords are read only at hidden prompts. Nothing is
  printed, logged, saved, put on a command line or in an environment variable.
  Each password is asked twice; the three must differ.
* Errors are printed without traceback, with every part of the URL redacted.

Which database (shared with migrate_neon.py)
* Only the typed URL is used. The app's settings, and with them the local .env
  and its demo and test database URLs, are blocked; inherited PG* variables are
  removed; PGSSLROOTCERT is the certifi bundle.

Safety
* The URL must pass app.check_database_url. TLS is proven on this machine's end
  of the connection (TLS 1.2+, CERT_REQUIRED, host name checked against the URL,
  verified chain, trust store = certifi). The server must be PostgreSQL 18.7
  (server_version_num 180007).
* Read-only preflight: alembic_version must be 0004; bookings and auth_sessions
  must be empty; employees may hold only the three approved emails (any other
  account stops the script, showing only a count).
* Repeatable: an approved account that already exists is left unchanged and its
  password is not asked for; only missing accounts are created. A new password
  must also differ from those of accounts created earlier (checked against their
  hashes in memory).
* Nothing is written until you type SEED.
* Read-only verification afterwards: exactly the three approved employees, each
  active, with the approved name, an Argon2id hash that the password entered for
  it verifies against, and no other privileges (the employees table has no role
  or admin column at all); bookings and auth_sessions still empty.
* Sends no email and changes no setting: REGISTRATION_ENABLED is not touched.

Exit status: 0 success, 1 not started, 2 stopped by a check, 3 error, 130 interrupted.
"""

import asyncio
import getpass
import sys
from collections.abc import Callable
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from migrate_neon import (  # noqa: E402
    Redactor,
    Stop,
    check,
    check_client_tls,
    check_server_version,
    isolate_process_environment,
    read_only,
)
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.auth.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, verify_password  # noqa: E402
from app.check_database_url import check_database_url  # noqa: E402
from app.seed import seed_employees  # noqa: E402

APPROVED = (
    ("Alex Morgan", "alex.morgan@example.com"),
    ("Sam Rivera", "sam.rivera@example.com"),
    ("Jordan Lee", "jordan.lee@example.com"),
)
APPROVED_EMAILS = tuple(email for _name, email in APPROVED)
REQUIRED_REVISION = "0004"
# Every column the employees table has. A new column (a role, an admin flag)
# would change what "ordinary employee" means, so it stops the script.
EMPLOYEE_COLUMNS = [
    "created_at",
    "email",
    "full_name",
    "id",
    "is_active",
    "password_hash",
    "updated_at",
]
PASSWORD_ATTEMPTS = 3
CONNECT_TIMEOUT_SECONDS = 15

STATE_QUERIES = {
    "server_version": "SHOW server_version",
    "server_version_num": "SHOW server_version_num",
    "transaction_read_only": "SHOW transaction_read_only",
    "alembic_version": "SELECT string_agg(version_num, ',') FROM alembic_version",
    "bookings": "SELECT count(*) FROM bookings",
    "auth_sessions": "SELECT count(*) FROM auth_sessions",
    "employee_columns": """
        SELECT column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'employees' ORDER BY 1""",
    "employees": "SELECT email || '|' || full_name || '|' || is_active::text FROM employees",
    "hashes": "SELECT email || '|' || coalesce(password_hash, '') FROM employees",
}


def _rows(found: dict[str, list], key: str) -> list[list[str]]:
    return [row.split("|", 2) for row in found[key]]


async def read_state(engine) -> dict[str, list]:
    return await read_only(engine, STATE_QUERIES)


def check_state(found: dict[str, list], *, neon: bool, after: bool) -> dict[str, str]:
    """Shared by preflight and verification. Returns email -> stored hash."""
    one = {key: (value[0] if value else None) for key, value in found.items()}
    check(one["transaction_read_only"] == "on", "checks run in a read-only transaction")
    if neon:
        check_server_version(one["server_version_num"], one["server_version"])
    check(
        one["alembic_version"] == REQUIRED_REVISION,
        f"Alembic revision {REQUIRED_REVISION}",
        f"the database is at {one['alembic_version']}",
    )
    check(one["bookings"] == 0, "bookings is empty", f"{one['bookings']} rows")
    check(one["auth_sessions"] == 0, "auth_sessions is empty", f"{one['auth_sessions']} rows")
    check(
        found["employee_columns"] == EMPLOYEE_COLUMNS,
        "employees has no role or admin column (every account is an ordinary employee)",
        f"columns are {found['employee_columns']}",
    )
    employees = _rows(found, "employees")
    unexpected = [e for e, _n, _a in employees if e not in APPROVED_EMAILS]
    check(not unexpected, "no employee accounts other than the approved ones", f"{len(unexpected)}")
    by_email = {email: name for name, email in APPROVED}
    for email, name, active in employees:
        check(name == by_email[email], f"{email}: name is {by_email[email]}", "a different name")
        check(active == "true", f"{email}: active", "the account is deactivated")
    present = sorted(e for e, _n, _a in employees)
    if after:
        check(present == sorted(APPROVED_EMAILS), "all three approved employees exist")
    else:
        print(f"  INFO  approved accounts already present: {len(present)} of {len(APPROVED)}")
    return {email: hashed for email, hashed in (r.split("|", 1) for r in found["hashes"])}


def ask_password(
    name: str,
    email: str,
    others: list[str],
    existing_hashes: list[str],
    prompt: Callable[[str], str],
) -> str:
    for _attempt in range(PASSWORD_ATTEMPTS):
        first = prompt(f"  Password for {name} <{email}> (hidden): ")
        second = prompt("  Repeat it (hidden): ")
        if first != second:
            print("  The two entries did not match. Try again.")
        elif not MIN_PASSWORD_LENGTH <= len(first) <= MAX_PASSWORD_LENGTH:
            print(
                f"  It must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters."
                " Try again."
            )
        elif first in others or any(verify_password(first, h) for h in existing_hashes):
            print("  Each account needs a different password. Try again.")
        else:
            return first
    raise Stop(f"no acceptable password for {email} after {PASSWORD_ATTEMPTS} attempts")


async def run(
    url: str,
    *,
    neon: bool,
    require_tls: bool,
    prompt: Callable[[str], str],
    confirm: Callable[[str], str],
) -> int:
    print("[1/5] Checking the URL (nothing is shown)")
    if neon:
        failures = [c for c in check_database_url(url) if not c.ok]
        for failure in failures:
            print(f"  STOP  {failure.rule}: {failure.fix}")
        if failures:
            return 1
        print("  PASS  all URL checks (postgresql+asyncpg, direct Neon host, ssl=verify-full)")

    engine = create_async_engine(url, connect_args={"timeout": CONNECT_TIMEOUT_SECONDS})
    passwords: dict[str, str] = {}
    try:
        print("\n[2/5] Connection and read-only preflight")
        if require_tls:
            await check_client_tls(engine, make_url(url).host, require_certifi=neon)
        stored = check_state(await read_state(engine), neon=neon, after=False)

        print("\n[3/5] Passwords (hidden; each asked twice; all three different)")
        missing = [(n, e) for n, e in APPROVED if e not in stored]
        for email in APPROVED_EMAILS:
            if email in stored:
                print(f"  {email}: already exists, left unchanged (no password asked)")
        existing = [h for h in stored.values() if h]
        for name, email in missing:
            passwords[email] = ask_password(name, email, list(passwords.values()), existing, prompt)

        print("\n[4/5] About to create:")
        if not missing:
            print("  nothing: all three approved accounts already exist")
        for name, email in missing:
            print(f"  {name} <{email}>: active ordinary employee")
        if missing:
            if (await asyncio.to_thread(confirm, "  Type SEED to create them: ")).strip() != "SEED":
                print("  Not confirmed. Nothing was changed.")
                return 1
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            for name, email in missing:  # one commit per account: a rerun resumes
                async with sessions() as db:
                    [result] = await seed_employees(db, [(name, email)], passwords[email])
                print(f"  {result.email}: {result.outcome}")

        print("\n[5/5] Read-only verification")
        stored = check_state(await read_state(engine), neon=neon, after=True)
        for email in APPROVED_EMAILS:
            check(stored[email].startswith("$argon2id$"), f"{email}: Argon2id password hash")
            if email in passwords:
                check(
                    verify_password(passwords[email], stored[email]),
                    f"{email}: the password entered verifies against the stored hash",
                )
    except Stop as stop:
        print(f"\nSTOPPED at: {stop}. Report this output; do not retry blindly.")
        return 2
    finally:
        passwords.clear()
        await engine.dispose()
    print("\nSUCCESS: the three demo employees exist and were verified. No email was sent.")
    return 0


def main() -> int:
    if len(sys.argv) > 1:
        print("This script takes no arguments: everything is asked for at hidden prompts.")
        return 1
    isolate_process_environment()
    url = getpass.getpass("Neon DATABASE_URL (input hidden): ").strip()
    if not url:
        print("No URL given. Nothing was done.")
        return 1
    try:
        redact = Redactor(url)
    except Exception:
        print("STOP  the input is not a valid URL. Nothing was done.")
        return 1
    try:
        return asyncio.run(
            run(url, neon=True, require_tls=True, prompt=getpass.getpass, confirm=input)
        )
    except KeyboardInterrupt:
        print("\nInterrupted. Accounts already reported as created stay; run again to finish.")
        return 130
    except Exception as exc:  # never a traceback: it could quote connection details
        print(f"\nFAILED: {type(exc).__name__}: {redact(exc)}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
