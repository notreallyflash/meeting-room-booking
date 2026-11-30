"""Booking endpoints: create, list own, view own, cancel own."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, field_validator

from app.api.validators import NoNul
from app.auth.dependencies import CurrentEmployee
from app.bookings import service
from app.bookings.rules import BookingRuleError, validate_booking_time
from app.config import AppSettings
from app.db import DbSession
from app.models import TITLE_MAX_LENGTH, Booking

DESCRIPTION_MAX_LENGTH = 2000

router = APIRouter(prefix="/bookings", tags=["bookings"])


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


def booking_out(booking: Booking, tz: ZoneInfo) -> BookingOut:
    """Times are stored in UTC and returned in the office time zone, with its offset."""
    return BookingOut(
        id=booking.id,
        title=booking.title,
        description=booking.description,
        start_at=booking.start_at.astimezone(tz),
        end_at=booking.end_at.astimezone(tz),
        status=booking.status,
        created_at=booking.created_at.astimezone(tz),
        updated_at=booking.updated_at.astimezone(tz),
    )


def _not_found() -> HTTPException:
    # Same answer whether the booking is missing or someone else's.
    return HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_booking(
    body: BookingCreate, employee: CurrentEmployee, db: DbSession, settings: AppSettings
) -> BookingOut:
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
        )
    except service.BookingConflictError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The room is already booked for some or all of that time."
        ) from error
    return booking_out(booking, settings.tz)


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
    booking_id: uuid.UUID, employee: CurrentEmployee, db: DbSession, settings: AppSettings
) -> BookingOut:
    """Cancel one of your own bookings. Returns the booking with status 'cancelled'."""
    booking = await service.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise _not_found()
    try:
        booking = await service.cancel_booking(db, booking, datetime.now(UTC))
    except service.BookingEndedError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This booking has already ended and cannot be cancelled."
        ) from error
    return booking_out(booking, settings.tz)
