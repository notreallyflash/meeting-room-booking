"""Booking endpoints: create, list own, view own, cancel own, re-sync own.

Creating and cancelling also update Google Calendar when it is configured (design
G1.5, app.calendar_sync). The booking and the calendar work it implies are saved
together first; then one attempt is made at once, and the background worker retries
whatever is left. The calendar never undoes or blocks a booking. Own bookings carry
their calendar_sync state in every answer.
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

from app import calendar_sync, meetings
from app.api.validators import NoNul
from app.auth.dependencies import CurrentEmployee
from app.bookings import service
from app.bookings.rules import BookingRuleError, validate_booking_time
from app.calendar_sync import SessionFactory
from app.config import AppSettings
from app.db import DbSession
from app.google_calendar import AppCalendarSync, CalendarSync, SyncStatus
from app.models import ATTENDEE_COUNT_MAX, TITLE_MAX_LENGTH, Booking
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
    # True when an Office Administrator cancelled it on the booker's behalf; the reason
    # is the one they gave (shown to the booker). Who did it is not shown here.
    cancelled_by_office: bool = False
    cancel_reason: str | None = None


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
        cancelled_by_office=booking.cancelled_by is not None,
        cancel_reason=booking.cancel_reason,
    )


class OwnBookingOut(BookingOut):
    """One of your own bookings, with where its Google Calendar event stands.

    calendar_sync: "synced" (the calendar matches the booking), "pending" (not yet;
    retried automatically), "failed" (retrying stopped; POST
    /bookings/{id}/calendar-sync tries again), "disabled" (sync is off), or null
    (nothing recorded yet: a booking from before sync state was kept).
    """

    calendar_sync: SyncStatus | None
    # Whether anything is written in the booking's meeting workspace (app.meetings).
    has_workspace: bool = False


class BookingChangeOut(OwnBookingOut):
    """A booking just created, cancelled or re-synced. calendar_sync is never null here."""

    calendar_sync: SyncStatus


def _own_out(
    booking: Booking,
    settings: AppSettings,
    calendar: CalendarSync,
    state: str | None,
    has_workspace: bool,
) -> OwnBookingOut:
    return OwnBookingOut(
        **booking_out(booking, settings.tz).model_dump(),
        calendar_sync=calendar_sync.shown_status(calendar.enabled, state),
        has_workspace=has_workspace,
    )


def _not_found() -> HTTPException:
    # Same answer whether the booking is missing or someone else's.
    return HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")


async def _sync_now(
    sessions: SessionFactory, calendar: CalendarSync, booking: Booking
) -> SyncStatus:
    """One immediate attempt for a saved booking change. Never raises: the booking and
    its calendar work are already committed, and the worker retries what is left."""
    if not calendar.enabled:
        return "disabled"
    try:
        return await calendar_sync.sync_now(sessions, calendar, booking.id)
    except Exception as error:  # e.g. the database briefly unreachable after the commit
        logger.warning(
            "Google Calendar sync deferred for booking %s: %s", booking.id, type(error).__name__
        )
        return "pending"


async def _change_out(
    db: DbSession, booking: Booking, settings: AppSettings, sync: SyncStatus
) -> BookingChangeOut:
    written = await meetings.with_content(db, [booking.id])
    return BookingChangeOut(
        **booking_out(booking, settings.tz).model_dump(),
        calendar_sync=sync,
        has_workspace=booking.id in written,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_booking(
    body: BookingCreate,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
    sessions: SessionFactory,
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
            track_calendar=calendar.enabled,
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
    sync = await _sync_now(sessions, calendar, booking)
    return await _change_out(db, booking, settings, sync)


@router.get("/mine")
async def my_bookings(
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
    scope: service.Scope = "upcoming",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[OwnBookingOut]:
    bookings = await service.list_own_bookings(db, employee.id, scope, datetime.now(UTC), limit)
    ids = [booking.id for booking in bookings]
    found = await calendar_sync.states(db, ids)
    written = await meetings.with_content(db, ids)
    return [
        _own_out(booking, settings, calendar, found.get(booking.id), booking.id in written)
        for booking in bookings
    ]


@router.get("/{booking_id}")
async def booking_details(
    booking_id: uuid.UUID,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
) -> OwnBookingOut:
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    found = await calendar_sync.states(db, [booking.id])
    written = await meetings.with_content(db, [booking.id])
    return _own_out(booking, settings, calendar, found.get(booking.id), booking.id in written)


@router.delete("/{booking_id}")
async def cancel_booking(
    booking_id: uuid.UUID,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
    sessions: SessionFactory,
) -> BookingChangeOut:
    """Cancel one of your own bookings. Returns the booking with status 'cancelled'.

    Cancelling an already cancelled booking also asks Google to delete its event
    again, which is harmless when it is already gone.
    """
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    try:
        booking = await service.cancel_booking(
            db, booking, datetime.now(UTC), track_calendar=calendar.enabled
        )
    except service.BookingEndedError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This booking has already ended and cannot be cancelled."
        ) from error
    sync = await _sync_now(sessions, calendar, booking)
    return await _change_out(db, booking, settings, sync)


@router.post("/{booking_id}/calendar-sync")
async def resync_calendar(
    booking_id: uuid.UUID,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    calendar: AppCalendarSync,
    sessions: SessionFactory,
) -> BookingChangeOut:
    """Try the Google Calendar step again for one of your own bookings, now.

    A confirmed booking gets its event (created, or an existing one checked); a
    cancelled one has its event deleted. The attempt count starts again, so a booking
    whose retries stopped ("failed") is retried automatically again too. Safe to
    repeat: the event id is fixed, so a repeat is normally recognised by Google (best
    effort, see app.google_calendar). The booking itself is not changed.
    """
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    if not calendar.enabled:
        return await _change_out(db, booking, settings, "disabled")
    await calendar_sync.requeue(db, booking)
    sync = await _sync_now(sessions, calendar, booking)
    return await _change_out(db, booking, settings, sync)
