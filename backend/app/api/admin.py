"""Office Administrator endpoints (/api/v1/admin, migration 0012).

Every route depends on CurrentAdmin: signed out answers 401, an ordinary employee 403,
whatever the route. The web app hides these screens from employees, but that is only
convenience; this check is the authorisation. Every change writes an audit row in the
same transaction (app.admin).

Admins see bookers' names and emails and booking titles (there are no private
bookings yet; docs/V2_SPEC.md B.6). Descriptions are never listed here.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app import admin, calendar_sync
from app.api.bookings import _sync_now
from app.api.validators import NoNul
from app.auth.dependencies import CurrentAdmin
from app.calendar_sync import SessionFactory
from app.config import AppSettings
from app.db import DbSession
from app.google_calendar import AppCalendarSync, SyncStatus
from app.models import (
    CANCEL_REASON_MAX_LENGTH,
    CANCEL_REASON_MIN_LENGTH,
    AdminAudit,
    Booking,
    BookingStatus,
    CalendarSyncRecord,
    Employee,
    Room,
)
from app.rooms import RoomCreate, RoomRead, RoomUpdate

router = APIRouter(prefix="/admin", tags=["admin"])

Reason = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=CANCEL_REASON_MIN_LENGTH,
        max_length=CANCEL_REASON_MAX_LENGTH,
    ),
    NoNul,
]
OptionalReason = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True, max_length=CANCEL_REASON_MAX_LENGTH),
    NoNul,
]
# A page of bookings or audit rows.
PAGE_MAX = 200


def _http(error: admin.AdminError) -> HTTPException:
    if isinstance(error, admin.NotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, admin.ConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


# --- Rooms ------------------------------------------------------------------------------


class AdminRoomOut(RoomRead):
    """A room as an admin sees it: inactive ones too, with its upcoming bookings."""

    upcoming_bookings: int


class ActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: OptionalReason = None


@router.get("/rooms")
async def list_rooms(_admin: CurrentAdmin, db: DbSession) -> list[AdminRoomOut]:
    """Every room, active or not, by name."""
    counts = await admin.upcoming_counts(db, datetime.now(UTC))
    rooms = await db.scalars(select(Room).order_by(func.lower(Room.name), Room.id))
    return [
        AdminRoomOut(
            **RoomRead.model_validate(room).model_dump(),
            upcoming_bookings=counts.get(room.id, 0),
        )
        for room in rooms
    ]


async def _room_out(db: DbSession, room: Room) -> AdminRoomOut:
    counts = await admin.upcoming_counts(db, datetime.now(UTC))
    return AdminRoomOut(
        **RoomRead.model_validate(room).model_dump(), upcoming_bookings=counts.get(room.id, 0)
    )


def _duplicate_name(error: IntegrityError) -> HTTPException:
    if "uq_rooms_lower_name" in str(error.orig):
        return HTTPException(status.HTTP_409_CONFLICT, "A room with that name already exists.")
    raise error


@router.post("/rooms", status_code=status.HTTP_201_CREATED)
async def create_room(body: RoomCreate, actor: CurrentAdmin, db: DbSession) -> AdminRoomOut:
    try:
        room = await admin.create_room(
            db,
            actor,
            name=body.name,
            capacity=body.capacity,
            description=body.description,
            amenities=body.amenities,
        )
    except admin.AdminError as error:
        raise _http(error) from None
    except IntegrityError as error:
        await db.rollback()
        raise _duplicate_name(error) from None
    return await _room_out(db, room)


@router.patch("/rooms/{room_id}")
async def update_room(
    room_id: uuid.UUID, body: RoomUpdate, actor: CurrentAdmin, db: DbSession
) -> AdminRoomOut:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Nothing to change.")
    try:
        room = await admin.update_room(db, actor, room_id, changes)
    except admin.AdminError as error:
        await db.rollback()
        raise _http(error) from None
    except IntegrityError as error:
        await db.rollback()
        raise _duplicate_name(error) from None
    return await _room_out(db, room)


@router.post("/rooms/{room_id}/deactivate")
async def deactivate_room(
    room_id: uuid.UUID, body: ActivationRequest, actor: CurrentAdmin, db: DbSession
) -> AdminRoomOut:
    """Hide a room from new bookings. Its existing bookings stay exactly as they are."""
    try:
        room, _ = await admin.set_room_active(db, actor, room_id, False, body.reason)
    except admin.AdminError as error:
        await db.rollback()
        raise _http(error) from None
    return await _room_out(db, room)


@router.post("/rooms/{room_id}/activate")
async def activate_room(
    room_id: uuid.UUID, body: ActivationRequest, actor: CurrentAdmin, db: DbSession
) -> AdminRoomOut:
    try:
        room, _ = await admin.set_room_active(db, actor, room_id, True, body.reason)
    except admin.AdminError as error:
        await db.rollback()
        raise _http(error) from None
    return await _room_out(db, room)


# --- Bookings ---------------------------------------------------------------------------


class AdminBookingOut(BaseModel):
    id: uuid.UUID
    title: str
    start_at: datetime
    end_at: datetime
    status: Literal["confirmed", "cancelled"]
    room_id: uuid.UUID
    room_name: str
    attendee_count: int | None
    employee_id: uuid.UUID
    employee_name: str
    employee_email: str
    created_at: datetime
    cancelled_by_name: str | None
    cancel_reason: str | None
    calendar_sync: SyncStatus | None


class AdminBookingPage(BaseModel):
    bookings: list[AdminBookingOut]
    total: int


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


@router.get("/bookings")
async def list_bookings(
    _admin: CurrentAdmin,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    room_id: uuid.UUID | None = None,
    employee_id: uuid.UUID | None = None,
    booking_status: Annotated[
        Literal["confirmed", "cancelled"] | None, Query(alias="status")
    ] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    sync_state: Annotated[Literal["pending", "failed"] | None, Query(alias="calendar_sync")] = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminBookingPage:
    """Bookings of every employee, soonest first. from/to are office dates (inclusive)
    on the booking's start; search matches the title, booker name or email.

    calendar_sync: only bookings whose Google Calendar event is in that state, "pending"
    (still being worked on) or "failed" (retrying stopped). It matches what the answer
    shows as calendar_sync, so while sync is off, when every booking shows "disabled",
    it matches nothing.
    """
    tz = settings.tz
    canceller = aliased(Employee)
    filters = []
    if start is not None:
        filters.append(Booking.start_at >= datetime.combine(start, datetime.min.time(), tz))
    if end is not None:
        filters.append(
            Booking.start_at < datetime.combine(end + timedelta(days=1), datetime.min.time(), tz)
        )
    if room_id is not None:
        filters.append(Booking.room_id == room_id)
    if employee_id is not None:
        filters.append(Booking.employee_id == employee_id)
    if booking_status is not None:
        filters.append(Booking.status == booking_status)
    if sync_state is not None:
        if calendar.enabled:
            # A subquery, not a join: one row per booking whatever is added here later,
            # and the count and the page below are filtered alike.
            filters.append(
                Booking.id.in_(
                    select(CalendarSyncRecord.booking_id).where(
                        CalendarSyncRecord.state == sync_state
                    )
                )
            )
        else:
            filters.append(false())
    if search:
        pattern = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        filters.append(
            or_(
                Booking.title.ilike(pattern, escape="\\"),
                Employee.full_name.ilike(pattern, escape="\\"),
                Employee.email.ilike(pattern, escape="\\"),
            )
        )
    base = (
        select(Booking, Room.name, Employee.full_name, Employee.email, canceller.full_name)
        .join(Room, Room.id == Booking.room_id)
        .join(Employee, Employee.id == Booking.employee_id)
        .outerjoin(canceller, canceller.id == Booking.cancelled_by)
        .where(*filters)
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (
        await db.execute(
            base.order_by(Booking.start_at.asc(), Booking.id).limit(limit).offset(offset)
        )
    ).all()
    states = await calendar_sync.states(db, [row[0].id for row in rows])
    return AdminBookingPage(
        total=total,
        bookings=[
            AdminBookingOut(
                id=booking.id,
                title=booking.title,
                start_at=booking.start_at.astimezone(tz),
                end_at=booking.end_at.astimezone(tz),
                status=booking.status,
                room_id=booking.room_id,
                room_name=room_name,
                attendee_count=booking.attendee_count,
                employee_id=booking.employee_id,
                employee_name=name,
                employee_email=email,
                created_at=booking.created_at.astimezone(tz),
                cancelled_by_name=cancelled_by,
                cancel_reason=booking.cancel_reason,
                calendar_sync=calendar_sync.shown_status(calendar.enabled, states.get(booking.id)),
            )
            for booking, room_name, name, email, cancelled_by in rows
        ],
    )


class AdminCancelOut(BaseModel):
    id: uuid.UUID
    status: Literal["cancelled"]
    cancel_reason: str
    calendar_sync: SyncStatus


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(
    booking_id: uuid.UUID,
    body: CancelRequest,
    actor: CurrentAdmin,
    db: DbSession,
    calendar: AppCalendarSync,
    sessions: SessionFactory,
) -> AdminCancelOut:
    """Cancel an employee's booking on their behalf, with a reason they will see."""
    try:
        booking = await admin.cancel_on_behalf(
            db,
            actor,
            booking_id,
            body.reason,
            datetime.now(UTC),
            track_calendar=calendar.enabled,
        )
    except admin.AdminError as error:
        await db.rollback()
        raise _http(error) from None
    sync = await _sync_now(sessions, calendar, booking)
    return AdminCancelOut(
        id=booking.id,
        status=BookingStatus.CANCELLED.value,
        cancel_reason=booking.cancel_reason or "",
        calendar_sync=sync,
    )


# --- Utilisation ------------------------------------------------------------------------


class UtilisationOut(BaseModel):
    room_id: uuid.UUID
    room_name: str
    is_active: bool
    capacity: int | None
    bookings: int
    booked_minutes: int
    open_minutes: int
    utilisation: float | None = Field(description="Booked share of open time, 0 to 1")
    average_attendees: float | None


@router.get("/utilisation")
async def room_utilisation(
    _admin: CurrentAdmin,
    db: DbSession,
    settings: AppSettings,
    start: Annotated[date, Query(alias="from")],
    end: Annotated[date, Query(alias="to")],
) -> list[UtilisationOut]:
    """Per room, over the office's open hours and working days from `from` to `to`
    (office dates, inclusive, at most 92 days): confirmed bookings only."""
    try:
        found = await admin.utilisation(db, settings, start, end)
    except admin.AdminError as error:
        raise _http(error) from None
    return [
        UtilisationOut(
            room_id=item.room_id,
            room_name=item.room_name,
            is_active=item.is_active,
            capacity=item.capacity,
            bookings=item.bookings,
            booked_minutes=item.booked_minutes,
            open_minutes=item.open_minutes,
            utilisation=None if item.utilisation is None else round(item.utilisation, 4),
            average_attendees=item.average_attendees,
        )
        for item in found
    ]


# --- Audit trail and policies (read-only) -------------------------------------------------


class AuditOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor_name: str | None  # None: the owner's operator tool
    action: str
    target_type: str
    target_id: uuid.UUID
    reason: str | None
    detail: dict[str, object]


@router.get("/audit")
async def audit_trail(
    _admin: CurrentAdmin,
    db: DbSession,
    settings: AppSettings,
    target_type: Literal["room", "booking", "employee"] | None = None,
    target_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditOut]:
    """The audit trail, newest first."""
    query = select(AdminAudit, Employee.full_name).outerjoin(
        Employee, Employee.id == AdminAudit.actor_id
    )
    if target_type is not None:
        query = query.where(AdminAudit.target_type == target_type)
    if target_id is not None:
        query = query.where(AdminAudit.target_id == target_id)
    rows = (
        await db.execute(
            query.order_by(AdminAudit.created_at.desc(), AdminAudit.id).limit(limit).offset(offset)
        )
    ).all()
    return [
        AuditOut(
            id=entry.id,
            created_at=entry.created_at.astimezone(settings.tz),
            actor_name=name,
            action=entry.action,
            target_type=entry.target_type,
            target_id=entry.target_id,
            reason=entry.reason,
            detail=entry.detail,
        )
        for entry, name in rows
    ]


class PoliciesOut(BaseModel):
    """The booking rules in force. Set by environment variables (DEPLOYMENT.md, section 2)
    and changed by a redeploy, not in the app."""

    office_timezone: str
    slot_minutes: int
    office_open: str | None
    office_close: str | None
    working_days: list[str] | None
    max_booking_minutes: int | None
    max_advance_days: int | None


@router.get("/policies")
async def policies(_admin: CurrentAdmin, settings: AppSettings) -> PoliciesOut:
    return PoliciesOut(
        office_timezone=settings.office_timezone,
        slot_minutes=settings.slot_minutes,
        office_open=settings.office_open.isoformat("minutes") if settings.office_open else None,
        office_close=(
            settings.office_close.isoformat("minutes") if settings.office_close else None
        ),
        working_days=settings.working_days,
        max_booking_minutes=settings.max_booking_minutes,
        max_advance_days=settings.max_advance_days,
    )
