"""Sign-in method: work email and password."""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import dummy_hash, hash_password, needs_rehash, verify_password
from app.auth.sessions import lock_employee
from app.models import Employee


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def authenticate(db: AsyncSession, email: str, password: str) -> Employee | None:
    """Return the employee if the credentials are valid and the account is active.

    Unknown email, wrong password, inactive account and password-less account
    all return None after the same amount of hashing work, so a caller cannot
    tell which one happened.

    Two short transactions, with no database connection held in between:

    1. Look the employee up, then end the transaction, which returns the
       connection to the pool.
    2. Verify the password with Argon2 (and prepare a rehash if needed). This is
       deliberately slow, so it runs off the event loop and holds no connection,
       transaction or lock: slow logins cannot starve other requests of
       connections, and a password reset is never held up by someone's login.
    3. Start a new transaction, lock and re-read the employee's row, and recheck
       it. On success the row stays locked until the caller's transaction ends,
       so the session the caller creates cannot outlive a concurrent password
       reset or deactivation (see sessions.lock_employee).
    """
    employee = await db.scalar(select(Employee).where(Employee.email == normalize_email(email)))
    usable = employee is not None and employee.is_active and employee.password_hash is not None
    # Keep plain values: ending the transaction expires the loaded ORM object.
    employee_id = employee.id if usable else None
    stored_hash = employee.password_hash if usable else dummy_hash()
    await db.rollback()  # read-only so far; releases the connection

    matches = await asyncio.to_thread(verify_password, password, stored_hash)
    if not (usable and matches):
        return None
    new_hash = (
        await asyncio.to_thread(hash_password, password) if needs_rehash(stored_hash) else None
    )

    # Recheck under the lock: if the password was reset or the account
    # deactivated while we were hashing, the password we checked is stale.
    employee = await lock_employee(db, employee_id)
    if employee is None or not employee.is_active or employee.password_hash != stored_hash:
        return None

    if new_hash is not None:
        # Same password, stronger parameters: other devices stay signed in.
        employee.password_hash = new_hash
    return employee
