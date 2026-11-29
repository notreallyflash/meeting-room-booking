"""Availability endpoint: one day's bookings and free/booked intervals."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.auth.dependencies import CurrentEmployee
from app.bookings import schedule, service
from app.config import AppSettings
from app.db import DbSession

router = APIRouter(tags=["availability"])

# Technical bounds that keep date arithmetic and the database in range; not a booking policy.
EARLIEST_DATE = date(2000, 1, 1)
LATEST_DATE = date(2100, 12, 31)


class Window(BaseModel):
    start_at: datetime
    end_at: datetime


class ScheduledBooking(BaseModel):
    """What every signed-in employee may see about a booking on the schedule.

    Only the booker's name is shared. Their email and the booking's description
    are not; the description is visible to the booker through /bookings/{id}.
    """

    id: uuid.UUID
    title: str
    start_at: datetime
    end_at: datetime
    booked_by: str
    is_mine: bool


class IntervalOut(BaseModel):
    start_at: datetime
    end_at: datetime
    status: Literal["free", "booked"]
    booking_id: uuid.UUID | None


class Availability(BaseModel):
    date: date
    timezone: str
    room_name: str
    slot_minutes: int
    is_working_day: bool
    window: Window | None  # the bookable part of the day; null on a non-working day
    bookings: list[ScheduledBooking]
    intervals: list[IntervalOut]


@router.get("/availability")
async def availability(
    day: Annotated[
        date, Query(alias="date", description="Day in the office time zone, YYYY-MM-DD")
    ],
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
) -> Availability:
    if not EARLIEST_DATE <= day <= LATEST_DATE:
        raise HTTPException(
            422,
            f"The date must be between {EARLIEST_DATE} and {LATEST_DATE}.",
        )
    tz = settings.tz
    day_start, day_end = schedule.day_bounds(day, tz)
    window = schedule.operating_window(day, settings)
    # Everything confirmed that touches this calendar day, including a booking
    # that started the day before and runs past midnight.
    found = await service.confirmed_bookings_between(db, day_start, day_end)

    intervals = (
        schedule.build_intervals(window, [booking for booking, _ in found]) if window else []
    )

    return Availability(
        date=day,
        timezone=settings.office_timezone,
        room_name=settings.room_name,
        slot_minutes=settings.slot_minutes,
        is_working_day=window is not None,
        window=Window(start_at=window[0], end_at=window[1]) if window else None,
        bookings=[
            ScheduledBooking(
                id=booking.id,
                title=booking.title,
                start_at=booking.start_at.astimezone(tz),
                end_at=booking.end_at.astimezone(tz),
                booked_by=full_name,
                is_mine=booking.employee_id == employee.id,
            )
            for booking, full_name in found
        ],
        intervals=[
            IntervalOut(
                start_at=interval.start_at.astimezone(tz),
                end_at=interval.end_at.astimezone(tz),
                status=interval.status,
                booking_id=interval.booking_id,
            )
            for interval in intervals
        ],
    )
