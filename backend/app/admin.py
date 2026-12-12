"""Office Administrator operations (migration 0012). Routes: app/api/admin.py.

Every operation that changes something writes exactly one admin_audit row in the same
transaction as the change: either both are saved or neither is. Authorisation is not
checked here; every caller is behind app.auth.dependencies.CurrentAdmin (or is the
owner's operator tool, scripts/admin_role.py).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import calendar_sync
from app.bookings.rules import is_working_day
from app.config import Settings
from app.models import AdminAudit, AuditAction, Booking, BookingStatus, Employee, Room
from app.rooms import HQ_ROOM_ID

# The longest period utilisation is computed for at once.
UTILISATION_MAX_DAYS = 92


class AdminError(Exception):
    """A refused admin operation; the message is safe to show to the admin."""


class NotFoundError(AdminError):
    pass


class ConflictError(AdminError):
    pass


def audit(
    db: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: AuditAction,
    target_type: str,
    target_id: uuid.UUID,
    reason: str | None = None,
    detail: dict[str, object] | None = None,
) -> AdminAudit:
    """Add one audit row to the current transaction (committed with the change)."""
    entry = AdminAudit(
        actor_id=actor_id,
        action=action.value,
        target_type=target_type,
        target_id=target_id,
        reason=reason,
        detail=detail or {},
    )
    db.add(entry)
    return entry


# --- Rooms ------------------------------------------------------------------------------


def _jsonable(value: object) -> object:
    return list(value) if isinstance(value, list | tuple) else value


async def upcoming_counts(db: AsyncSession, now: datetime) -> dict[uuid.UUID, int]:
    """Future (not yet ended) confirmed bookings per room."""
    rows = await db.execute(
        select(Booking.room_id, func.count())
        .where(Booking.status == BookingStatus.CONFIRMED, Booking.end_at > now)
        .group_by(Booking.room_id)
    )
    return {room_id: count for room_id, count in rows.all()}


async def _name_taken(db: AsyncSession, name: str, other_than: uuid.UUID | None) -> bool:
    query = select(Room.id).where(func.lower(Room.name) == name.lower())
    if other_than is not None:
        query = query.where(Room.id != other_than)
    return await db.scalar(query) is not None


async def create_room(
    db: AsyncSession,
    actor: Employee,
    *,
    name: str,
    capacity: int,
    description: str | None,
    amenities: list[str],
) -> Room:
    if await _name_taken(db, name, None):
        raise ConflictError(f"A room named {name!r} already exists.")
    room = Room(name=name, capacity=capacity, description=description, amenities=amenities)
    db.add(room)
    await db.flush()  # the unique name index has the last word on a race
    audit(
        db,
        actor_id=actor.id,
        action=AuditAction.ROOM_CREATE,
        target_type="room",
        target_id=room.id,
        detail={
            "name": name,
            "capacity": capacity,
            "description": description,
            "amenities": list(amenities),
        },
    )
    await db.commit()
    await db.refresh(room)
    return room


async def _locked_room(db: AsyncSession, room_id: uuid.UUID) -> Room:
    """The room row FOR UPDATE: a booking being made in it (FOR SHARE) finishes first,
    and none starts until this transaction ends (docs/V2_SPEC.md, B.1)."""
    room = await db.scalar(
        select(Room)
        .where(Room.id == room_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if room is None:
        raise NotFoundError("Room not found.")
    return room


async def update_room(
    db: AsyncSession, actor: Employee, room_id: uuid.UUID, changes: dict[str, object]
) -> Room:
    """Change some of name, capacity, description and amenities. Existing bookings are
    never changed (a lower capacity applies to new bookings only)."""
    room = await _locked_room(db, room_id)
    if "capacity" in changes and changes["capacity"] is None:
        raise AdminError("A room's capacity cannot be removed, only changed.")
    name = changes.get("name")
    if isinstance(name, str) and await _name_taken(db, name, room.id):
        raise ConflictError(f"A room named {name!r} already exists.")
    changed: dict[str, object] = {}
    for field, new in changes.items():
        old = getattr(room, field)
        if _jsonable(old) != _jsonable(new):
            changed[field] = {"from": _jsonable(old), "to": _jsonable(new)}
            setattr(room, field, new)
    if not changed:  # nothing to save or audit; end the transaction (and the lock)
        await db.commit()
        await db.refresh(room)
        return room
    audit(
        db,
        actor_id=actor.id,
        action=AuditAction.ROOM_UPDATE,
        target_type="room",
        target_id=room.id,
        detail=changed,
    )
    await db.commit()
    await db.refresh(room)
    return room


async def set_room_active(
    db: AsyncSession, actor: Employee, room_id: uuid.UUID, active: bool, reason: str | None
) -> tuple[Room, int]:
    """Deactivate or reactivate a room. Deactivation never cancels or moves bookings:
    returns the room and its upcoming confirmed bookings, which stay as they are."""
    room = await _locked_room(db, room_id)
    if active is False and room.id == HQ_ROOM_ID:
        raise ConflictError("The HQ room cannot be deactivated: V1 clients book it by default.")
    upcoming = (await upcoming_counts(db, datetime.now(UTC))).get(room.id, 0)
    if room.is_active == active:  # already so: nothing to save or audit
        await db.commit()
        await db.refresh(room)
        return room, upcoming
    room.is_active = active
    audit(
        db,
        actor_id=actor.id,
        action=AuditAction.ROOM_ACTIVATE if active else AuditAction.ROOM_DEACTIVATE,
        target_type="room",
        target_id=room.id,
        reason=reason,
        detail={"upcoming_bookings": upcoming},
    )
    await db.commit()
    await db.refresh(room)
    return room, upcoming


# --- Bookings ---------------------------------------------------------------------------


async def cancel_on_behalf(
    db: AsyncSession,
    actor: Employee,
    booking_id: uuid.UUID,
    reason: str,
    now: datetime,
    *,
    track_calendar: bool,
) -> Booking:
    """Cancel someone's confirmed, not yet ended booking, recording who and why.

    The booking row is locked, so a cancellation by its booker at the same moment
    either happens first (then this answers 409) or waits for this one.
    """
    booking = await db.scalar(
        select(Booking)
        .where(Booking.id == booking_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if booking is None:
        raise NotFoundError("Booking not found.")
    if booking.status != BookingStatus.CONFIRMED:
        raise ConflictError("This booking is already cancelled.")
    if booking.end_at <= now:
        raise ConflictError("This booking has already ended and cannot be cancelled.")
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_by = actor.id
    booking.cancel_reason = reason
    if track_calendar:
        await calendar_sync.mark_absent(db, booking.id)
    audit(
        db,
        actor_id=actor.id,
        action=AuditAction.BOOKING_CANCEL,
        target_type="booking",
        target_id=booking.id,
        reason=reason,
        detail={
            "employee_id": str(booking.employee_id),
            "room_id": str(booking.room_id),
            "start_at": booking.start_at.isoformat(),
            "end_at": booking.end_at.isoformat(),
        },
    )
    await db.commit()
    await db.refresh(booking)
    return booking


# --- Utilisation ------------------------------------------------------------------------


@dataclass(frozen=True)
class RoomUtilisation:
    room_id: uuid.UUID
    room_name: str
    is_active: bool
    capacity: int | None
    bookings: int
    booked_minutes: int
    open_minutes: int
    average_attendees: float | None

    @property
    def utilisation(self) -> float | None:
        """Share of the open time that was booked, 0 to 1 (None if never open)."""
        return self.booked_minutes / self.open_minutes if self.open_minutes else None


def _open_windows(settings: Settings, first: date, last: date) -> list[tuple[datetime, datetime]]:
    """The office's open time on each working day from first to last, in UTC."""
    tz = settings.tz
    opens = settings.office_open or time(0, 0)
    windows = []
    day = first
    while day <= last:
        if is_working_day(day, settings):
            start = datetime.combine(day, opens, tzinfo=tz)
            end = (
                datetime.combine(day, settings.office_close, tzinfo=tz)
                if settings.office_close is not None
                else datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=tz)
            )
            windows.append((start.astimezone(UTC), end.astimezone(UTC)))
        day += timedelta(days=1)
    return windows


async def utilisation(
    db: AsyncSession, settings: Settings, first: date, last: date
) -> list[RoomUtilisation]:
    """Per room, over the office's open time from `first` to `last` (office dates,
    inclusive): confirmed bookings, their minutes within open time, and the open
    minutes. Cancelled bookings are not counted. Inactive rooms are included."""
    if last < first:
        raise AdminError("The period ends before it starts.")
    if (last - first).days + 1 > UTILISATION_MAX_DAYS:
        raise AdminError(f"Choose a period of at most {UTILISATION_MAX_DAYS} days.")
    windows = _open_windows(settings, first, last)
    open_minutes = sum(int((end - start).total_seconds() // 60) for start, end in windows)
    rooms = list(await db.scalars(select(Room).order_by(func.lower(Room.name), Room.id)))
    if not windows:
        return [
            RoomUtilisation(r.id, r.name, r.is_active, r.capacity, 0, 0, 0, None) for r in rooms
        ]
    period_start, period_end = windows[0][0], windows[-1][1]
    bookings = (
        await db.execute(
            select(Booking.room_id, Booking.start_at, Booking.end_at, Booking.attendee_count).where(
                Booking.status == BookingStatus.CONFIRMED,
                and_(Booking.start_at < period_end, Booking.end_at > period_start),
            )
        )
    ).all()
    booked: dict[uuid.UUID, int] = {}
    counted: dict[uuid.UUID, int] = {}
    attendees: dict[uuid.UUID, list[int]] = {}
    for room_id, start_at, end_at, attendee_count in bookings:
        minutes = 0
        for window_start, window_end in windows:
            overlap = min(end_at, window_end) - max(start_at, window_start)
            if overlap > timedelta(0):
                minutes += int(overlap.total_seconds() // 60)
        if minutes:
            booked[room_id] = booked.get(room_id, 0) + minutes
            counted[room_id] = counted.get(room_id, 0) + 1
            if attendee_count is not None:
                attendees.setdefault(room_id, []).append(attendee_count)
    return [
        RoomUtilisation(
            room_id=room.id,
            room_name=room.name,
            is_active=room.is_active,
            capacity=room.capacity,
            bookings=counted.get(room.id, 0),
            booked_minutes=booked.get(room.id, 0),
            open_minutes=open_minutes,
            average_attendees=(
                round(sum(attendees[room.id]) / len(attendees[room.id]), 1)
                if attendees.get(room.id)
                else None
            ),
        )
        for room in rooms
    ]
