"""Rooms: fixed values shared by the model, the migrations' tests and future endpoints.

The migrations (0006 and later) repeat these values as literals, because migrations
must never import application code that may change after they are written. A test
(tests/test_room_migrations.py) asserts that the two copies are identical.
"""

import uuid
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

# The room every V1 booking belongs to. Inserted by migration 0006 with this fixed id,
# the production ROOM_NAME at the time the migration was written (render.yaml), and an
# unknown capacity (NULL): V1 never stored a seat count, and none is invented.
HQ_ROOM_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
# Its name as 0006 inserted it (0006 and the 0006 to 0008 downgrade guards use it).
HQ_ROOM_ORIGINAL_NAME = "HQ Meeting Room"
# Its name from migration 0010 on: the corporate room names.
HQ_ROOM_NAME = "Classroom"

# The corporate names migration 0010 gives the rooms with these fixed ids, where they
# exist (the HQ room everywhere; the other two where the demo rooms were seeded).
# id -> (name before 0010, name from 0010 on). Room ...0004 is not renamed yet.
CORPORATE_RENAMES: dict[uuid.UUID, tuple[str, str]] = {
    HQ_ROOM_ID: (HQ_ROOM_ORIGINAL_NAME, HQ_ROOM_NAME),
    uuid.UUID("00000000-0000-4000-8000-000000000002"): ("Boardroom", "Meeting Room"),
    uuid.UUID("00000000-0000-4000-8000-000000000003"): ("Collaboration Room", "Workspace"),
}

# The only amenity codes a room may list. Changing this list needs a migration that
# replaces ck_rooms_amenities_valid (see docs/V2_SPEC.md, B.1).
AMENITY_CODES: tuple[str, ...] = (
    "display",
    "video_conferencing",
    "whiteboard",
    "speakerphone",
    "wheelchair_access",
)
MAX_AMENITIES = 20

CAPACITY_MIN = 1
CAPACITY_MAX = 500
ROOM_NAME_MAX_LENGTH = 100
ROOM_DESCRIPTION_MAX_LENGTH = 1000


def normalise_amenities(codes: list[str]) -> list[str]:
    """Known codes only, without duplicates, in a stable (sorted) order.

    The database enforces that every code is known; it cannot reject duplicates
    without a subquery, so the API removes them before writing.
    """
    unknown = sorted({code for code in codes if code not in AMENITY_CODES})
    if unknown:
        raise ValueError(f"unknown amenity codes: {', '.join(unknown)}")
    return sorted(set(codes))


RoomName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=ROOM_NAME_MAX_LENGTH)
]
Capacity = Annotated[int, Field(ge=CAPACITY_MIN, le=CAPACITY_MAX, strict=True)]
Amenities = Annotated[
    list[str], Field(max_length=MAX_AMENITIES), AfterValidator(normalise_amenities)
]


class RoomCreate(BaseModel):
    """A new room. Capacity is always required: only the migration-seeded HQ room
    may have an unknown (NULL) capacity."""

    model_config = ConfigDict(extra="forbid")

    name: RoomName
    capacity: Capacity
    description: Annotated[str, Field(max_length=ROOM_DESCRIPTION_MAX_LENGTH)] | None = None
    amenities: Amenities = []


class RoomUpdate(BaseModel):
    """Some of a room's fields, for an admin (PATCH /admin/rooms/{id}). Only the fields
    sent are changed; at least one must be sent. Capacity can be set (the HQ room's
    unknown one included) but never removed."""

    model_config = ConfigDict(extra="forbid")

    name: RoomName | None = None
    capacity: Capacity | None = None
    description: Annotated[str, Field(max_length=ROOM_DESCRIPTION_MAX_LENGTH)] | None = None
    amenities: Amenities | None = None


class RoomRead(BaseModel):
    """A room as the API returns it. capacity is None only for the HQ room until an
    admin configures it; such a room must not be offered as bookable."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    capacity: int | None
    description: str | None
    amenities: list[str]
    is_active: bool
