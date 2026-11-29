"""Database operations for bookings."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Booking, BookingStatus, Employee

EXCLUSION_VIOLATION = "23P01"  # PostgreSQL error code raised by ex_bookings_no_overlap
CREATE_BOOKING_LOCK = 0x4D52424B  # arbitrary fixed key ("MRBK") for the advisory lock

Scope = Literal["upcoming", "past"]


class BookingConflictError(Exception):
    """The requested time overlaps an existing confirmed booking."""


class BookingEndedError(Exception):
    """The booking is already over and can no longer be cancelled."""


def _is_overlap_violation(error: IntegrityError) -> bool:
    code = getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)
    return code == EXCLUSION_VIOLATION or "ex_bookings_no_overlap" in str(error.orig)


async def has_conflict(db: AsyncSession, start_at: datetime, end_at: datetime) -> bool:
    """True if a confirmed booking overlaps the half-open interval [start_at, end_at)."""
    found = await db.scalar(
        select(Booking.id)
        .where(
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_at < end_at,
            Booking.end_at > start_at,
        )
        .limit(1)
    )
    return found is not None


async def create_booking(
    db: AsyncSession,
    employee_id: uuid.UUID,
    *,
    title: str,
    description: str | None,
    start_at: datetime,
    end_at: datetime,
) -> Booking:
    """Store a confirmed booking, or raise BookingConflictError if the time is taken.

    Three layers, from friendliest to strictest:
    1. A transaction-scoped advisory lock makes booking requests take turns, so
       the check below sees every booking that was committed before it.
    2. The overlap check gives a clear answer without a database error.
    3. The exclusion constraint is the guarantee. It holds even for writes that
       bypass this function, and turns any overlap into BookingConflictError.
    """
    await db.execute(select(func.pg_advisory_xact_lock(CREATE_BOOKING_LOCK)))
    if await has_conflict(db, start_at, end_at):
        await db.rollback()  # release the lock straight away
        raise BookingConflictError

    booking = Booking(
        employee_id=employee_id,
        title=title,
        description=description,
        start_at=start_at.astimezone(UTC),
        end_at=end_at.astimezone(UTC),
        status=BookingStatus.CONFIRMED,
    )
    db.add(booking)
    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        if _is_overlap_violation(error):
            raise BookingConflictError from error
        raise
    await db.refresh(booking)
    return booking


async def confirmed_bookings_between(
    db: AsyncSession, start_at: datetime, end_at: datetime
) -> list[tuple[Booking, str]]:
    """Confirmed bookings overlapping [start_at, end_at), each with the booker's name."""
    rows = await db.execute(
        select(Booking, Employee.full_name)
        .join(Employee, Employee.id == Booking.employee_id)
        .where(
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_at < end_at,
            Booking.end_at > start_at,
        )
        .order_by(Booking.start_at)
    )
    return [(booking, full_name) for booking, full_name in rows]


async def list_own_bookings(
    db: AsyncSession, employee_id: uuid.UUID, scope: Scope, now: datetime, limit: int
) -> list[Booking]:
    """Every booking of the employee falls in exactly one scope.

    upcoming: confirmed and not yet ended (includes one in progress), soonest first.
    past:     ended or cancelled, most recent first.
    """
    query = select(Booking).where(Booking.employee_id == employee_id)
    if scope == "upcoming":
        query = query.where(
            Booking.status == BookingStatus.CONFIRMED, Booking.end_at > now
        ).order_by(Booking.start_at.asc())
    else:
        query = query.where(
            or_(Booking.status == BookingStatus.CANCELLED, Booking.end_at <= now)
        ).order_by(Booking.start_at.desc())
    return list(await db.scalars(query.limit(limit)))


async def get_own_booking(
    db: AsyncSession, employee_id: uuid.UUID, booking_id: uuid.UUID
) -> Booking | None:
    """The booking, only if it belongs to the employee."""
    return await db.scalar(
        select(Booking).where(Booking.id == booking_id, Booking.employee_id == employee_id)
    )


async def cancel_booking(db: AsyncSession, booking: Booking, now: datetime) -> Booking:
    """Mark the booking cancelled, which frees its slot. The row is kept.

    Cancelling an already cancelled booking changes nothing and succeeds.
    A booking that has already ended cannot be cancelled.
    """
    if booking.status == BookingStatus.CANCELLED:
        return booking
    if booking.end_at <= now:
        raise BookingEndedError
    booking.status = BookingStatus.CANCELLED
    await db.commit()
    await db.refresh(booking)
    return booking
