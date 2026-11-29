"""Sign-in method: work email and password."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import dummy_hash, hash_password, needs_rehash, verify_password
from app.models import Employee


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def authenticate(db: AsyncSession, email: str, password: str) -> Employee | None:
    """Return the employee if the credentials are valid and the account is active.

    Unknown email, wrong password, inactive account and password-less account
    all return None after the same amount of hashing work, so a caller cannot
    tell which one happened.
    """
    employee = await db.scalar(select(Employee).where(Employee.email == normalize_email(email)))
    usable = employee is not None and employee.is_active and employee.password_hash is not None
    stored_hash = employee.password_hash if usable else dummy_hash()

    # Argon2 is deliberately slow; run it off the event loop.
    matches = await asyncio.to_thread(verify_password, password, stored_hash)
    if not (usable and matches):
        return None

    if needs_rehash(stored_hash):
        employee.password_hash = await asyncio.to_thread(hash_password, password)
    return employee
