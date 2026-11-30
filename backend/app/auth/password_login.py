"""Sign-in method: work email and password."""

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import dummy_hash, hash_password, needs_rehash, verify_password
from app.auth.sessions import lock_employee
from app.models import Employee

T = TypeVar("T")


def normalize_email(email: str) -> str:
    return email.strip().lower()


class HashingBusy(Exception):
    """Too many password checks are already running or waiting in this process."""


class HashGate:
    """Runs Argon2 work on a small dedicated thread pool, with a bounded queue.

    At most `concurrency` hashes run at once in this process (each Argon2 call
    with library defaults uses about 64 MiB and several CPU cores' worth of
    work), and at most `queue` more may wait. Anything beyond that is refused
    straight away with HashingBusy rather than piling up. The count covers a
    job until its thread actually finishes, even if the request is abandoned.
    """

    def __init__(self, concurrency: int, queue: int) -> None:
        self._executor = ThreadPoolExecutor(concurrency, thread_name_prefix="argon2")
        self._capacity = concurrency + queue
        self._in_flight = 0
        self._lock = threading.Lock()

    async def run(self, work: Callable[..., T], *args: object) -> T:
        with self._lock:
            if self._in_flight >= self._capacity:
                raise HashingBusy
            self._in_flight += 1
        try:
            job: Future[T] = self._executor.submit(work, *args)
        except BaseException:
            self._release()
            raise
        job.add_done_callback(lambda _job: self._release())
        return await asyncio.wrap_future(job)

    def _release(self) -> None:
        with self._lock:
            self._in_flight -= 1


@lru_cache
def hash_gate(concurrency: int, queue: int) -> HashGate:
    """One gate per process (per configuration, so tests can use small ones)."""
    return HashGate(concurrency, queue)


async def authenticate(
    db: AsyncSession, email: str, password: str, gate: HashGate
) -> Employee | None:
    """Return the employee if the credentials are valid and the account is active.

    Unknown email, wrong password, inactive account and password-less account
    all return None after the same amount of hashing work, so a caller cannot
    tell which one happened. Raises HashingBusy if `gate` is full.

    Two short transactions, with no database connection held in between:

    1. Look the employee up, then end the transaction, which returns the
       connection to the pool.
    2. Verify the password with Argon2 (and prepare a rehash if needed) on the
       gate's threads. This is deliberately slow, so it holds no connection,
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

    matches = await gate.run(verify_password, password, stored_hash)
    if not (usable and matches):
        return None
    new_hash = await gate.run(hash_password, password) if needs_rehash(stored_hash) else None

    # Recheck under the lock: if the password was reset or the account
    # deactivated while we were hashing, the password we checked is stale.
    employee = await lock_employee(db, employee_id)
    if employee is None or not employee.is_active or employee.password_hash != stored_hash:
        return None

    if new_hash is not None:
        # Same password, stronger parameters: other devices stay signed in.
        employee.password_hash = new_hash
    return employee
