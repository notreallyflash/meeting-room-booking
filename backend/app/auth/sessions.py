"""Server-side sessions. Independent of how the employee proved their identity."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuthSession, Employee

COOKIE_NAME = "mrb_session"


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(db: AsyncSession, employee: Employee, lifetime: timedelta) -> str:
    """Start a session and return its token. The token itself is never stored."""
    now = datetime.now(UTC)
    await db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))  # housekeeping

    token = secrets.token_urlsafe(32)
    db.add(
        AuthSession(
            employee_id=employee.id,
            token_hash=_hash_token(token),
            expires_at=now + lifetime,
        )
    )
    await db.flush()
    return token


async def get_session_employee(db: AsyncSession, token: str) -> Employee | None:
    """Return the active employee owning a valid, unexpired session token."""
    return await db.scalar(
        select(Employee)
        .join(AuthSession, AuthSession.employee_id == Employee.id)
        .where(
            AuthSession.token_hash == _hash_token(token),
            AuthSession.expires_at > datetime.now(UTC),
            Employee.is_active,
        )
    )


async def revoke_session(db: AsyncSession, token: str) -> None:
    await db.execute(delete(AuthSession).where(AuthSession.token_hash == _hash_token(token)))
