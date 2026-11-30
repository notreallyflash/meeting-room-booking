"""ORM models.

Alembic imports this module so that every model is registered on Base.metadata.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

__all__ = ["AuthSession", "Base", "Booking", "BookingStatus", "Employee", "LoginThrottle"]


class Employee(Base):
    """A person who can use the system.

    Identity is deliberately independent of how the person signs in.
    password_hash is only used by email-and-password login and is NULL for an
    employee who has no local password (for example, a future SSO-only account).
    """

    __tablename__ = "employees"
    __table_args__ = (
        # Emails are stored lowercase so uniqueness is case-insensitive.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    full_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AuthSession(Base):
    """A signed-in browser session.

    The browser holds a random token in a cookie; only its SHA-256 hash is
    stored here, so a leaked database cannot be used to impersonate anyone.
    Deleting the row signs the session out immediately.
    """

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LoginThrottle(Base):
    """A login-attempt counter for one source IP or one email address.

    Kept in the database so every API process shares it. Only an HMAC-SHA256 of
    the key is stored (never the IP or email itself; see app/auth/throttle.py), and
    rows disappear once their window has passed.
    """

    __tablename__ = "login_throttles"

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer)


class BookingStatus(StrEnum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


TITLE_MAX_LENGTH = 200


class Booking(Base):
    """A reservation of the meeting room for the half-open interval [start_at, end_at).

    There is one room, so there is no room column. Times are stored in UTC.
    Cancelling sets status to 'cancelled'; rows are never deleted.
    """

    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="end_after_start"),
        CheckConstraint("status IN ('confirmed', 'cancelled')", name="status_valid"),
        CheckConstraint(
            f"char_length(btrim(title)) BETWEEN 1 AND {TITLE_MAX_LENGTH}", name="title_not_blank"
        ),
        # The guarantee that the room is never double-booked. PostgreSQL rejects
        # any confirmed booking whose time range overlaps another confirmed one,
        # even when two requests arrive at the same moment. '[)' makes the range
        # half-open, so one booking may end exactly when the next begins, and the
        # WHERE clause means a cancelled booking no longer blocks its slot.
        ExcludeConstraint(
            (text("tstzrange(start_at, end_at, '[)')"), "&&"),
            where=text("status = 'confirmed'"),
            using="gist",
            name="ex_bookings_no_overlap",
        ),
        Index("ix_bookings_employee_id_start_at", "employee_id", "start_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # RESTRICT: booking history must not vanish with an employee; deactivate instead.
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        Text, server_default=text("'confirmed'"), default=BookingStatus.CONFIRMED
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
