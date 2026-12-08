"""Rooms endpoint: the read-only list of rooms that can be booked.

Only active rooms are listed, ordered by name (case-insensitive), so every room a
signed-in employee sees here is one POST /bookings accepts. A room's capacity is null
while it is unknown, which is the case only for the HQ room until an admin sets it.
Creating, editing and deactivating rooms, and any listing of inactive rooms, belong to
the admin endpoints (docs/V2_SPEC.md, B.1 and B.8, Slice 2).
"""

from fastapi import APIRouter
from sqlalchemy import func, select, true

from app.auth.dependencies import CurrentEmployee
from app.db import DbSession
from app.models import Room
from app.rooms import RoomRead

router = APIRouter(prefix="/rooms", tags=["rooms"])


@router.get("")
async def list_rooms(_employee: CurrentEmployee, db: DbSession) -> list[RoomRead]:
    """Every active room, by name. lower(name) is unique, so the order is total."""
    rooms = await db.scalars(
        select(Room).where(Room.is_active.is_(true())).order_by(func.lower(Room.name), Room.id)
    )
    return [RoomRead.model_validate(room) for room in rooms]
