"""Meeting Workspace endpoints.

Three routers, kept apart so that no route serves two kinds of caller:

* workspace_router, under /bookings/{booking_id}/workspace: the booker only. Every
  route first loads the booking with get_own_booking, and anyone else (an Office
  Administrator and the assignee of an item included) gets the same 404 as for a
  booking that does not exist, so nothing shows whether a workspace is there.
* actions_router, under /action-items: what an employee was assigned, and what they
  assigned to others. The assignee's routes take no booking id, never read the notes,
  and answer with a model that has no field for them.
* employees_router: the name search used to choose an assignee. Id and name only.

Nothing here writes workspace text to a log, to Google Calendar, to email or to the
admin audit trail.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select

from app import meetings
from app.api.validators import NoNul
from app.auth import throttle
from app.auth.dependencies import CurrentEmployee
from app.bookings import service as bookings
from app.config import AppSettings
from app.db import DbSession
from app.models import (
    ITEM_TEXT_MAX_LENGTH,
    MAX_ITEMS_PER_KIND,
    NOTES_MAX_LENGTH,
    Booking,
    Employee,
    Room,
)

workspace_router = APIRouter(prefix="/bookings/{booking_id}/workspace", tags=["meeting workspace"])
actions_router = APIRouter(prefix="/action-items", tags=["meeting workspace"])
employees_router = APIRouter(prefix="/employees", tags=["meeting workspace"])

# The message of GET /bookings/{id} for a booking that is missing or someone else's.
NOT_FOUND = "Booking not found"
CANCELLED = "This booking was cancelled. Its meeting workspace can no longer be changed."
INVALID_ASSIGNEE = "Choose an active employee."

ItemText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=ITEM_TEXT_MAX_LENGTH),
    NoNul,
]


class PersonOut(BaseModel):
    id: uuid.UUID
    name: str
    active: bool  # false once the employee can no longer sign in


class ItemOut(BaseModel):
    id: uuid.UUID
    kind: Literal["agenda", "decision", "action"]
    text: str
    state: Literal["open", "done", "dropped"]
    created_at: datetime
    done_at: datetime | None
    due_on: date | None
    assignee: PersonOut | None


class WorkspaceBookingOut(BaseModel):
    id: uuid.UUID
    title: str
    start_at: datetime
    end_at: datetime
    status: Literal["confirmed", "cancelled"]
    room_name: str


class WorkspaceOut(BaseModel):
    """The whole workspace, for its booker. editable is false once the booking is
    cancelled: only action items' state and owner can then change."""

    booking: WorkspaceBookingOut
    editable: bool
    notes: str
    notes_version: int
    notes_saved_at: datetime | None
    agenda: list[ItemOut]
    decisions: list[ItemOut]
    actions: list[ItemOut]


class NotesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: Annotated[str, StringConstraints(max_length=NOTES_MAX_LENGTH), NoNul]
    # The notes_version this text was typed over.
    base_version: int = Field(ge=0)


class NotesOut(BaseModel):
    notes_version: int
    notes_saved_at: datetime | None


class ItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID  # chosen by the client, so a repeated request makes one item
    kind: Literal["agenda", "decision", "action"]
    text: ItemText
    assignee_id: uuid.UUID | None = None
    due_on: date | None = None

    @model_validator(mode="after")
    def _action_fields(self) -> "ItemCreate":
        if self.kind != "action" and (self.assignee_id is not None or self.due_on is not None):
            raise ValueError("only an action item has an owner or a due date")
        return self


class ItemUpdate(BaseModel):
    """Only the fields sent are changed. assignee_id and due_on may be sent as null."""

    model_config = ConfigDict(extra="forbid")

    text: ItemText | None = None
    state: Literal["open", "done", "dropped"] | None = None
    assignee_id: uuid.UUID | None = None
    due_on: date | None = None

    @model_validator(mode="after")
    def _something_valid(self) -> "ItemUpdate":
        if not self.model_fields_set:
            raise ValueError("nothing to change")
        for field in ("text", "state"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AgendaOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[uuid.UUID] = Field(max_length=MAX_ITEMS_PER_KIND)


class MeetingRefOut(BaseModel):
    """What the schedule already shows everyone about the meeting, and no more."""

    title: str
    date: date
    room_name: str
    booked_by: str


class AssignedActionOut(BaseModel):
    """An action item as its assignee sees it. There is no field here for notes,
    agenda, decisions or other items."""

    id: uuid.UUID
    text: str
    state: Literal["open", "done", "dropped"]
    due_on: date | None
    done_at: datetime | None
    meeting: MeetingRefOut
    # The booking, only when the assignee is also its booker and can open the workspace.
    booking_id: uuid.UUID | None


class DelegatedActionOut(BaseModel):
    """An action item in one of your own bookings that someone else owns."""

    id: uuid.UUID
    text: str
    state: Literal["open", "done", "dropped"]
    due_on: date | None
    done_at: datetime | None
    assignee: PersonOut
    booking_id: uuid.UUID
    meeting_title: str
    meeting_date: date
    room_name: str


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["open", "done"]


class EmployeeMatch(BaseModel):
    id: uuid.UUID
    name: str


def _person_out(person: meetings.Person | None) -> PersonOut | None:
    return (
        None if person is None else PersonOut(id=person.id, name=person.name, active=person.active)
    )


def _item_out(view: meetings.ItemView, tz: ZoneInfo) -> ItemOut:
    item = view.item
    return ItemOut(
        id=item.id,
        kind=item.kind,  # type: ignore[arg-type]
        text=item.text,
        state=item.state,  # type: ignore[arg-type]
        created_at=item.created_at.astimezone(tz),
        done_at=item.done_at.astimezone(tz) if item.done_at else None,
        due_on=item.due_on,
        assignee=_person_out(view.assignee),
    )


def _assigned_out(action: meetings.AssignedAction, tz: ZoneInfo) -> AssignedActionOut:
    return AssignedActionOut(
        id=action.id,
        text=action.text,
        state=action.state,  # type: ignore[arg-type]
        due_on=action.due_on,
        done_at=action.done_at.astimezone(tz) if action.done_at else None,
        meeting=MeetingRefOut(
            title=action.meeting_title,
            date=action.meeting_start_at.astimezone(tz).date(),
            room_name=action.room_name,
            booked_by=action.booked_by,
        ),
        booking_id=action.booking_id,
    )


async def _own_booking(db: DbSession, employee: Employee, booking_id: uuid.UUID) -> Booking:
    """The booking, for its owner only. The one gate of every booker route."""
    booking = await bookings.get_own_booking(db, employee.id, booking_id)
    if booking is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return booking


def _refusal(error: meetings.WorkspaceError) -> HTTPException:
    conflict = status.HTTP_409_CONFLICT
    match error:
        case meetings.BookingCancelledError():
            return HTTPException(conflict, CANCELLED)
        case meetings.NotesConflictError():
            return HTTPException(
                conflict, "These notes were changed somewhere else since you opened them."
            )
        case meetings.ItemIdInUseError():
            return HTTPException(conflict, "That item id is already in use.")
        case meetings.TooManyItemsError():
            return HTTPException(
                conflict, f"A meeting can have at most {MAX_ITEMS_PER_KIND} of these."
            )
        case meetings.AgendaChangedError():
            return HTTPException(conflict, "The agenda has changed. Reload it and try again.")
        case meetings.ActionClosedError():
            return HTTPException(conflict, "This action item was closed by the person who set it.")
        case meetings.InvalidAssigneeError():
            return HTTPException(422, INVALID_ASSIGNEE)
        case meetings.InvalidChangeError():
            return HTTPException(422, str(error))
        case _:
            return HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")


# --- The booker ---------------------------------------------------------------------


@workspace_router.get("")
async def read_workspace(
    booking_id: uuid.UUID, employee: CurrentEmployee, db: DbSession, settings: AppSettings
) -> WorkspaceOut:
    """The whole workspace of one of your own bookings. Reading creates nothing: a
    booking nothing was written for answers with empty notes at version 0."""
    booking = await _own_booking(db, employee, booking_id)
    workspace, views = await meetings.read_workspace(db, booking)
    room_name = await db.scalar(select(Room.name).where(Room.id == booking.room_id))
    tz = settings.tz
    items = [_item_out(view, tz) for view in views]
    saved_at = workspace.notes_saved_at if workspace else None
    return WorkspaceOut(
        booking=WorkspaceBookingOut(
            id=booking.id,
            title=booking.title,
            start_at=booking.start_at.astimezone(tz),
            end_at=booking.end_at.astimezone(tz),
            status=booking.status,  # type: ignore[arg-type]
            room_name=room_name or "",
        ),
        editable=booking.status == "confirmed",
        notes=workspace.notes if workspace else "",
        notes_version=workspace.version if workspace else 0,
        notes_saved_at=saved_at.astimezone(tz) if saved_at else None,
        agenda=[item for item in items if item.kind == "agenda"],
        decisions=[item for item in items if item.kind == "decision"],
        actions=[item for item in items if item.kind == "action"],
    )


@workspace_router.put("/notes")
async def save_notes(
    booking_id: uuid.UUID,
    body: NotesIn,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
) -> NotesOut:
    """Save the notes over the version they were typed on. 409 if that is no longer
    the current version (they were saved from another tab) or the booking is cancelled."""
    booking = await _own_booking(db, employee, booking_id)
    try:
        workspace = await meetings.save_notes(db, booking, body.notes, body.base_version)
    except meetings.WorkspaceError as error:
        raise _refusal(error) from error
    version, saved_at = workspace.version, workspace.notes_saved_at
    await db.commit()
    return NotesOut(
        notes_version=version,
        notes_saved_at=saved_at.astimezone(settings.tz) if saved_at else None,
    )


@workspace_router.post("/items", status_code=status.HTTP_201_CREATED)
async def create_item(
    booking_id: uuid.UUID,
    body: ItemCreate,
    response: Response,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
) -> ItemOut:
    """Add an agenda item, a decision or an action item. Sent again with the same id
    it answers 200 with the item already made."""
    booking = await _own_booking(db, employee, booking_id)
    try:
        item, created = await meetings.create_item(
            db,
            booking,
            item_id=body.id,
            kind=body.kind,
            text=body.text,
            assignee_id=body.assignee_id,
            due_on=body.due_on,
        )
    except meetings.WorkspaceError as error:
        raise _refusal(error) from error
    await db.commit()
    await db.refresh(item)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _item_out(await meetings.item_view(db, item), settings.tz)


@workspace_router.patch("/items/{item_id}")
async def update_item(
    booking_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemUpdate,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
) -> ItemOut:
    booking = await _own_booking(db, employee, booking_id)
    changes = {field: getattr(body, field) for field in body.model_fields_set}
    try:
        item = await meetings.update_item(db, booking, item_id, changes)
    except meetings.WorkspaceError as error:
        raise _refusal(error) from error
    await db.commit()
    await db.refresh(item)
    return _item_out(await meetings.item_view(db, item), settings.tz)


@workspace_router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(
    booking_id: uuid.UUID, item_id: uuid.UUID, employee: CurrentEmployee, db: DbSession
) -> None:
    booking = await _own_booking(db, employee, booking_id)
    try:
        await meetings.delete_item(db, booking, item_id)
    except meetings.WorkspaceError as error:
        raise _refusal(error) from error
    await db.commit()


@workspace_router.put("/agenda-order", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_agenda(
    booking_id: uuid.UUID, body: AgendaOrder, employee: CurrentEmployee, db: DbSession
) -> None:
    booking = await _own_booking(db, employee, booking_id)
    try:
        await meetings.reorder_agenda(db, booking, body.ids)
    except meetings.WorkspaceError as error:
        raise _refusal(error) from error
    await db.commit()


@actions_router.get("/assigned-by-me")
async def assigned_by_me(
    employee: CurrentEmployee, db: DbSession, settings: AppSettings
) -> list[DelegatedActionOut]:
    """Action items in your own bookings that you gave to someone else."""
    tz = settings.tz
    return [
        DelegatedActionOut(
            id=action.item.id,
            text=action.item.text,
            state=action.item.state,  # type: ignore[arg-type]
            due_on=action.item.due_on,
            done_at=action.item.done_at.astimezone(tz) if action.item.done_at else None,
            assignee=PersonOut(
                id=action.assignee.id, name=action.assignee.name, active=action.assignee.active
            ),
            booking_id=action.item.booking_id,
            meeting_title=action.meeting_title,
            meeting_date=action.meeting_start_at.astimezone(tz).date(),
            room_name=action.room_name,
        )
        for action in await meetings.assigned_by(db, employee.id)
    ]


# --- The assignee -------------------------------------------------------------------


@actions_router.get("/assigned-to-me")
async def assigned_to_me(
    employee: CurrentEmployee, db: DbSession, settings: AppSettings
) -> list[AssignedActionOut]:
    """The action items assigned to you now, each with its meeting's title, date,
    room and booker's name. Nothing else of those meetings."""
    return [
        _assigned_out(action, settings.tz) for action in await meetings.assigned_to(db, employee.id)
    ]


@actions_router.patch("/{item_id}/status")
async def set_status(
    item_id: uuid.UUID,
    body: StatusIn,
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
) -> AssignedActionOut:
    """Mark an action item assigned to you done, or open again. 404 for an item that is
    not assigned to you now, whether it never was, was reassigned or does not exist."""
    try:
        await meetings.set_own_status(db, employee.id, item_id, body.state)
    except meetings.ActionClosedError as error:
        raise _refusal(error) from error
    except meetings.ItemNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Action item not found") from error
    # Read back before committing, while the change still holds the row: if the item
    # is somehow no longer the caller's, nothing is kept and the answer is the usual 404.
    found = await meetings.assigned_to(db, employee.id, item_id)
    if not found:
        await db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Action item not found")
    await db.commit()
    return _assigned_out(found[0], settings.tz)


# --- Choosing an assignee -----------------------------------------------------------


@employees_router.get(
    "/search",
    responses={status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many searches"}},
)
async def search_employees(
    employee: CurrentEmployee,
    db: DbSession,
    settings: AppSettings,
    q: Annotated[str, Query(max_length=200)],
) -> list[EmployeeMatch]:
    """Find employees by name, to assign an action item: at most eight, id and name only.

    q needs at least two letters or digits. Only employees who can sign in are found.
    Each employee may search a limited number of times per window (429 after that).
    """
    query = meetings.searchable(q)
    if query is None:
        raise HTTPException(422, "Type at least two letters of a name.")
    retry_after = await throttle.reserve_employee_search(db, settings, employee.id)
    await db.commit()
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many searches. Try again in a few minutes.",
            headers={"Retry-After": str(retry_after)},
        )
    return [
        EmployeeMatch(id=employee_id, name=name)
        for employee_id, name in await meetings.search_employees(db, query)
    ]
