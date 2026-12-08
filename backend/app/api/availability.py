"""Availability endpoint: one room's bookings and free/booked intervals for one day.

Without room_id this is the V1 schedule, unchanged: the HQ room, with room_name from the
ROOM_NAME setting. With room_id it is that room's schedule, with the room's stored name.
This is a backward-compatible bridge for the multi-room frontend until GET /calendar
replaces /availability (docs/V2_SPEC.md, B.3).
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.auth.dependencies import CurrentEmployee
from app.bookings import schedule, service
from app.config import AppSettings
from app.db import DbSession
from app.models import Room
from app.rooms import HQ_ROOM_ID

router = APIRouter(tags=["availability"])

# Technical bounds that keep date arithmetic and the database in range; not a booking policy.
EARLIEST_DATE = date(2000, 1, 1)
LATEST_DATE = date(2100, 12, 31)
# The same answer for a room that does not exist and one that is inactive: GET /rooms
# lists active rooms only, so neither is a room the schedule can show.
ROOM_NOT_FOUND = "Room not found."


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
    room_id: Annotated[
        uuid.UUID | None,
        Query(description="An active room's id. Omitted: the HQ room, as in V1"),
    ] = None,
) -> Availability:
    if not EARLIEST_DATE <= day <= LATEST_DATE:
        raise HTTPException(
            422,
            f"The date must be between {EARLIEST_DATE} and {LATEST_DATE}.",
        )
    if room_id is None:
        # V1, unchanged: the HQ room under its configured name (docs/V2_SPEC.md, B.9 item 5).
        shown_room_id, room_name = HQ_ROOM_ID, settings.room_name
    else:
        room = await db.get(Room, room_id)
        if room is None or not room.is_active:
            raise HTTPException(404, ROOM_NOT_FOUND)
        shown_room_id, room_name = room.id, room.name
    tz = settings.tz
    day_start, day_end = schedule.day_bounds(day, tz)
    window = schedule.operating_window(day, settings)
    # Everything confirmed in this room that touches this calendar day, including a
    # booking that started the day before and runs past midnight. Other rooms' bookings
    # never appear in it.
    found = await service.confirmed_bookings_between(db, day_start, day_end, room_id=shown_room_id)

    intervals = (
        schedule.build_intervals(window, [booking for booking, _ in found]) if window else []
    )

    return Availability(
        date=day,
        timezone=settings.office_timezone,
        room_name=room_name,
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
