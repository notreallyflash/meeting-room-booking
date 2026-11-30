"""Create test employees. Safe to run repeatedly.

    python -m app.seed                                   # the default test employees
    python -m app.seed --email a@example.com --name "A"  # one specific employee
    python -m app.seed --reset-password                  # also update existing passwords

The password is never taken from the command line and never printed. It comes
from the SEED_EMPLOYEE_PASSWORD environment variable, or from a hidden prompt
when that variable is not set.
"""

import argparse
import asyncio
import getpass
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.password_login import normalize_email
from app.auth.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, hash_password
from app.auth.sessions import revoke_all_sessions
from app.db import get_engine, get_sessionmaker
from app.models import Employee

PASSWORD_ENV_VAR = "SEED_EMPLOYEE_PASSWORD"

# Fictitious people on the reserved example.com domain; not real accounts.
DEFAULT_TEST_EMPLOYEES = (
    ("Test Employee One", "employee1@example.com"),
    ("Test Employee Two", "employee2@example.com"),
    ("Test Employee Three", "employee3@example.com"),
)


class SeedError(Exception):
    """A problem the operator can fix; shown without a traceback."""


@dataclass(frozen=True)
class SeedResult:
    email: str
    outcome: str  # "created" | "already exists, unchanged" | "password reset"


def check_password(password: str) -> str:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise SeedError(
            f"The password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters long."
        )
    return password


def resolve_password() -> str:
    """Read the password from the environment, or prompt for it without echo."""
    from_env = os.environ.get(PASSWORD_ENV_VAR)
    if from_env:
        return check_password(from_env)
    if not sys.stdin.isatty():
        raise SeedError(f"Set {PASSWORD_ENV_VAR}, or run this in an interactive terminal.")
    password = getpass.getpass("Password for the seeded employees: ")
    if getpass.getpass("Repeat the password: ") != password:
        raise SeedError("The passwords did not match.")
    return check_password(password)


async def seed_employees(
    db: AsyncSession,
    employees: Sequence[tuple[str, str]],
    password: str,
    *,
    reset_password: bool = False,
) -> list[SeedResult]:
    """Create each (full_name, email) that does not exist yet. Commits on success."""
    check_password(password)
    results = []
    for full_name, raw_email in employees:
        email = normalize_email(raw_email)
        query = select(Employee).where(Employee.email == email)
        if reset_password:
            # Same lock a login takes before creating a session (sessions.lock_employee):
            # the new hash and the revocation commit together, never between a
            # login's password check and its new session.
            query = query.with_for_update()
        existing = await db.scalar(query)
        if existing is None:
            db.add(
                Employee(full_name=full_name, email=email, password_hash=hash_password(password))
            )
            outcome = "created"
        elif reset_password:
            existing.password_hash = hash_password(password)
            # A reset must lock out anyone still holding a session from before it.
            await revoke_all_sessions(db, existing.id)
            outcome = "password reset"
        else:
            outcome = "already exists, unchanged"
        results.append(SeedResult(email, outcome))
    await db.commit()
    return results


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed", description="Create test employees."
    )
    parser.add_argument("--email", help="work email of one employee to create")
    parser.add_argument("--name", help="full name of that employee")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="set the password again for employees that already exist",
    )
    args = parser.parse_args(argv)
    if bool(args.email) != bool(args.name):
        parser.error("--email and --name must be given together")
    return args


async def run(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    employees = [(args.name, args.email)] if args.email else list(DEFAULT_TEST_EMPLOYEES)
    try:
        password = resolve_password()
        async with get_sessionmaker()() as db:
            results = await seed_employees(
                db, employees, password, reset_password=args.reset_password
            )
    except SeedError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    for result in results:
        print(f"{result.email}: {result.outcome}")
    return 0


async def _main() -> int:
    try:
        return await run()
    finally:
        await get_engine().dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
