"""Database operations for bookings."""

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import calendar_sync
from app.models import Booking, BookingStatus, Employee, Room
from app.rooms import HQ_ROOM_ID

EXCLUSION_VIOLATION = "23P01"  # SQLSTATE of any exclusion-constraint violation
OVERLAP_CONSTRAINT = "ex_bookings_room_no_overlap"  # the only one on bookings (0008)
# First half of the two-part advisory lock key ("MRBK"); the second half is the room's.
# Two-part keys never collide with one-part keys, such as V1's lock on this same number.
BOOKING_LOCK_CLASS = 0x4D52424B

Scope = Literal["upcoming", "past"]


class BookingConflictError(Exception):
    """The requested time overlaps an existing confirmed booking in the same room."""


class BookingEndedError(Exception):
    """The booking is already over and can no longer be cancelled."""


class RoomNotFoundError(Exception):
    """The requested room does not exist."""


class RoomInactiveError(Exception):
    """The requested room has been deactivated and takes no new bookings."""


class AttendeeCountError(Exception):
    """The attendee count does not fit the room. The message is safe to show."""


def room_lock_key(room_id: uuid.UUID) -> int:
    """A signed 32-bit key for the room, the same in every process (unlike hash()).

    Two rooms that happen to share a key only take turns; correctness never
    depends on the key, because the exclusion constraint is the guarantee.
    """
    digest = hashlib.blake2b(room_id.bytes, digest_size=4).digest()
    return int.from_bytes(digest, "big", signed=True)


def _is_overlap_violation(error: IntegrityError) -> bool:
    """An exclusion violation of the room overlap constraint, and nothing else.

    The SQLSTATE decides. The constraint name, when the driver reports it, must be
    the overlap constraint; when it is missing, 23P01 can still only come from that
    constraint, the only exclusion constraint on bookings.
    """
    if getattr(error.orig, "sqlstate", None) != EXCLUSION_VIOLATION:
        return False
    constraint = getattr(error.orig.__cause__, "constraint_name", None)
    return constraint in (None, OVERLAP_CONSTRAINT)


async def has_conflict(
    db: AsyncSession, room_id: uuid.UUID, start_at: datetime, end_at: datetime
) -> bool:
    """True if a confirmed booking in the room overlaps the interval [start_at, end_at)."""
    found = await db.scalar(
        select(Booking.id)
        .where(
            Booking.room_id == room_id,
            Booking.status == BookingStatus.CONFIRMED,
            Booking.start_at < end_at,
            Booking.end_at > start_at,
        )
        .limit(1)
    )
    return found is not None


def _check_attendee_count(room: Room, attendee_count: int | None) -> None:
    if attendee_count is None:
        return  # optional, and never guessed
    if room.capacity is None:
        raise AttendeeCountError(
            "This room's capacity is not set yet, so an attendee count cannot be "
            "checked. Leave it out."
        )
    if attendee_count > room.capacity:
        raise AttendeeCountError(f"This room holds at most {room.capacity} people.")


async def create_booking(
    db: AsyncSession,
    employee_id: uuid.UUID,
    *,
    title: str,
    description: str | None,
    start_at: datetime,
    end_at: datetime,
    room_id: uuid.UUID = HQ_ROOM_ID,
    attendee_count: int | None = None,
    track_calendar: bool = False,
) -> Booking:
    """Store a confirmed booking in the room, or raise one of this module's errors.

    track_calendar: also record, in the same transaction, that the booking's Google
    Calendar event must be created (app.calendar_sync), so the work survives a crash.

    In one transaction, from friendliest to strictest:
    1. A transaction-scoped advisory lock on the room makes requests for the same
       room take turns, so the check in step 3 sees every booking committed before
       it. Requests for different rooms do not wait for each other.
    2. The room row is read FOR SHARE: it must exist and be active, and it stays
       that way (a deactivation, FOR UPDATE, waits) until this transaction ends.
       The attendee count is checked against its capacity.
    3. The overlap check gives a clear answer without a database error.
    4. The exclusion constraint is the guarantee. It holds even for writes that
       bypass this function, and turns any overlap into BookingConflictError.
    On every refusal the transaction is rolled back at once, releasing the locks.
    """
    await db.execute(select(func.pg_advisory_xact_lock(BOOKING_LOCK_CLASS, room_lock_key(room_id))))
    room = await db.scalar(select(Room).where(Room.id == room_id).with_for_update(read=True))
    try:
        if room is None:
            raise RoomNotFoundError
        if not room.is_active:
            raise RoomInactiveError
        _check_attendee_count(room, attendee_count)
        if await has_conflict(db, room_id, start_at, end_at):
            raise BookingConflictError
    except (RoomNotFoundError, RoomInactiveError, AttendeeCountError, BookingConflictError):
        await db.rollback()
        raise

    booking = Booking(
        employee_id=employee_id,
        room_id=room_id,
        attendee_count=attendee_count,
        title=title,
        description=description,
        start_at=start_at.astimezone(UTC),
        end_at=end_at.astimezone(UTC),
        status=BookingStatus.CONFIRMED,
    )
    db.add(booking)
    try:
        await db.flush()  # the exclusion constraint is checked here, and the id is known
        if track_calendar:
            await calendar_sync.mark_present(db, booking.id)
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        if _is_overlap_violation(error):
            raise BookingConflictError from error
        raise
    await db.refresh(booking)
    return booking


async def confirmed_bookings_between(
    db: AsyncSession,
    start_at: datetime,
    end_at: datetime,
    room_id: uuid.UUID = HQ_ROOM_ID,
) -> list[tuple[Booking, str]]:
    """Confirmed bookings in the room overlapping [start_at, end_at), with the booker's name."""
    rows = await db.execute(
        select(Booking, Employee.full_name)
        .join(Employee, Employee.id == Booking.employee_id)
        .where(
            Booking.room_id == room_id,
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


async def cancel_booking(
    db: AsyncSession, booking: Booking, now: datetime, *, track_calendar: bool = False
) -> Booking:
    """Mark the booking cancelled, which frees its slot. The row is kept.

    Cancelling an already cancelled booking changes nothing about the booking and
    succeeds. A booking that has already ended cannot be cancelled.

    track_calendar: also record, in the same transaction, that the booking's Google
    Calendar event must be deleted (app.calendar_sync). For a booking that was already
    cancelled this asks for the deletion again, which is harmless if it is done.
    """
    if booking.status == BookingStatus.CANCELLED:
        if track_calendar:
            await calendar_sync.mark_absent(db, booking.id)
            await db.commit()
        return booking
    if booking.end_at <= now:
        raise BookingEndedError
    booking.status = BookingStatus.CANCELLED
    if track_calendar:
        await calendar_sync.mark_absent(db, booking.id)
    await db.commit()
    await db.refresh(booking)
    return booking
