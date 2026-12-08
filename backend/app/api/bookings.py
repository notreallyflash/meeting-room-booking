"""Booking endpoints: create, list own, view own, cancel own, re-sync own.

Creating and cancelling also update Google Calendar when it is configured (demo
design G1, app.google_calendar). The booking is always saved first; the calendar
outcome is reported in calendar_sync and never undoes or blocks the booking.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from app.api.validators import NoNul
from app.auth.dependencies import CurrentEmployee
from app.bookings import service
from app.bookings.rules import BookingRuleError, validate_booking_time
from app.config import AppSettings
from app.db import DbSession
from app.google_calendar import AppCalendarSync, CalendarSync, EventDetails, SyncStatus
from app.models import ATTENDEE_COUNT_MAX, TITLE_MAX_LENGTH, Booking, BookingStatus, Room
from app.rooms import HQ_ROOM_ID

DESCRIPTION_MAX_LENGTH = 2000
CONFLICT_MESSAGE = "The room is already booked for some or all of that time."

router = APIRouter(prefix="/bookings", tags=["bookings"])
logger = logging.getLogger("uvicorn.error")


class BookingCreate(BaseModel):
    # Unknown fields are rejected, so a client cannot pass employee_id or status.
    model_config = ConfigDict(extra="forbid")

    title: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_LENGTH),
        NoNul,
    ]
    description: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=DESCRIPTION_MAX_LENGTH),
        NoNul,
    ] = None
    # Must carry a UTC offset, e.g. 2026-12-01T10:00:00+03:00 or ...T07:00:00Z.
    start_at: AwareDatetime
    end_at: AwareDatetime
    # Optional, for V1 clients: absent or null books the HQ room.
    room_id: uuid.UUID | None = None
    # Optional and never guessed. Strict: "8", 8.0 and true are refused, not converted.
    attendee_count: Annotated[int, Field(ge=1, le=ATTENDEE_COUNT_MAX, strict=True)] | None = None

    @field_validator("description")
    @classmethod
    def _blank_description_is_none(cls, value: str | None) -> str | None:
        return value or None


class BookingOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    start_at: datetime
    end_at: datetime
    status: Literal["confirmed", "cancelled"]
    created_at: datetime
    updated_at: datetime
    room_id: uuid.UUID
    attendee_count: int | None  # null when unknown, as for every V1 booking


def booking_out(booking: Booking, tz: ZoneInfo) -> BookingOut:
    """From the stored booking. Times are returned in the office time zone, with its offset."""
    return BookingOut(
        id=booking.id,
        title=booking.title,
        description=booking.description,
        start_at=booking.start_at.astimezone(tz),
        end_at=booking.end_at.astimezone(tz),
        status=booking.status,
        created_at=booking.created_at.astimezone(tz),
        updated_at=booking.updated_at.astimezone(tz),
        room_id=booking.room_id,
        attendee_count=booking.attendee_count,
    )


class BookingChangeOut(BookingOut):
    """A booking just created, cancelled or re-synced, with the Google Calendar outcome.

    calendar_sync: "synced" (the calendar matches the booking), "failed" (it may not;
    the booking is saved regardless, and the failure is not stored anywhere, so only
    POST /bookings/{id}/calendar-sync puts it right) or "disabled" (sync is off).
    """

    calendar_sync: SyncStatus


def _not_found() -> HTTPException:
    # Same answer whether the booking is missing or someone else's.
    return HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")


async def _sync_calendar(calendar: CalendarSync, db: DbSession, booking: Booking) -> SyncStatus:
    """Bring the booking's calendar event in line with it: present while it is confirmed,
    deleted once it is cancelled. Never raises: the booking is already saved."""
    try:
        if booking.status == BookingStatus.CONFIRMED:
            room = await db.get(Room, booking.room_id)
            return await calendar.ensure_event(
                EventDetails(
                    booking_id=booking.id,
                    title=booking.title,
                    start_at=booking.start_at,
                    end_at=booking.end_at,
                    room_name=room.name if room else "",
                )
            )
        return await calendar.remove_event(booking.id)
    except Exception as error:  # a bug here must not turn a saved booking into a 500
        logger.warning(
            "Google Calendar sync stopped for booking %s: %s", booking.id, type(error).__name__
        )
        return "failed"


def _change_out(booking: Booking, settings: AppSettings, sync: SyncStatus) -> BookingChangeOut:
    return BookingChangeOut(**booking_out(booking, settings.tz).model_dump(), calendar_sync=sync)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_booking(
    body: BookingCreate,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
) -> BookingChangeOut:
    try:
        validate_booking_time(body.start_at, body.end_at, settings, now=datetime.now(UTC))
    except BookingRuleError as error:
        raise HTTPException(422, str(error)) from error

    try:
        booking = await service.create_booking(
            db,
            employee.id,  # always the signed-in employee, never taken from the request
            title=body.title,
            description=body.description,
            start_at=body.start_at,
            end_at=body.end_at,
            room_id=body.room_id or HQ_ROOM_ID,
            attendee_count=body.attendee_count,
        )
    except service.RoomNotFoundError as error:
        raise HTTPException(422, "Room not found.") from error
    except service.RoomInactiveError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This room is not available for booking."
        ) from error
    except service.AttendeeCountError as error:
        raise HTTPException(422, str(error)) from error
    except service.BookingConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, CONFLICT_MESSAGE) from error
    sync = await _sync_calendar(calendar, db, booking)
    return _change_out(booking, settings, sync)


@router.get("/mine")
async def my_bookings(
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    scope: service.Scope = "upcoming",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[BookingOut]:
    bookings = await service.list_own_bookings(db, employee.id, scope, datetime.now(UTC), limit)
    return [booking_out(booking, settings.tz) for booking in bookings]


@router.get("/{booking_id}")
async def booking_details(
    booking_id: uuid.UUID, employee: CurrentEmployee, db: DbSession, settings: AppSettings
) -> BookingOut:
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    return booking_out(booking, settings.tz)


@router.delete("/{booking_id}")
async def cancel_booking(
    booking_id: uuid.UUID,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
) -> BookingChangeOut:
    """Cancel one of your own bookings. Returns the booking with status 'cancelled'.

    Cancelling an already cancelled booking also asks Google to delete its event
    again, which is harmless when it is already gone.
    """
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    try:
        booking = await service.cancel_booking(db, booking, datetime.now(UTC))
    except service.BookingEndedError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This booking has already ended and cannot be cancelled."
        ) from error
    sync = await _sync_calendar(calendar, db, booking)
    return _change_out(booking, settings, sync)


@router.post("/{booking_id}/calendar-sync")
async def resync_calendar(
    booking_id: uuid.UUID,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
) -> BookingChangeOut:
    """Try the Google Calendar step again for one of your own bookings.

    A confirmed booking gets its event (created, or an existing one checked); a
    cancelled one has its event deleted. Safe to repeat: the event id is fixed, so a
    repeat is normally recognised by Google (best effort, see app.google_calendar).
    The booking itself is not changed.
    """
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    sync = await _sync_calendar(calendar, db, booking)
    return _change_out(booking, settings, sync)
