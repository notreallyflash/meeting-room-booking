"""Meeting Workspace: the notes, agenda, decisions and action items of a booking.

Who may do what is decided by the callers' queries, not here and not in the browser:

* The booker's routes (app.api.meetings) first load the booking with
  bookings.service.get_own_booking, which finds it only for its owner. Everything in
  this module that takes a Booking was handed one found that way, and reads or writes
  items by that booking's id, so an item id from another workspace matches nothing.
* The assignee's functions (assigned_to, set_own_status) take the signed-in employee's
  id and put it in the WHERE clause. They never read meeting_workspaces, so they have
  no notes to return, and an item stops matching the moment it is reassigned.

Every function leaves committing to its caller: one request is one transaction, and a
request that is refused part-way commits nothing (not even the workspace row that the
first write creates).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import case, delete, exists, func, or_, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import (
    MAX_ITEMS_PER_KIND,
    Booking,
    BookingStatus,
    Employee,
    ItemKind,
    ItemState,
    MeetingItem,
    MeetingWorkspace,
    Room,
)

EMPLOYEE_SEARCH_LIMIT = 8
EMPLOYEE_SEARCH_MIN_CHARACTERS = 2
EMPLOYEE_SEARCH_MAX_LENGTH = 60
ACTION_LIST_LIMIT = 200

STATES_BY_KIND: dict[str, frozenset[str]] = {
    ItemKind.AGENDA: frozenset({ItemState.OPEN, ItemState.DONE}),
    ItemKind.DECISION: frozenset({ItemState.OPEN}),
    ItemKind.ACTION: frozenset({ItemState.OPEN, ItemState.DONE, ItemState.DROPPED}),
}
# What the booker may still change on a cancelled booking: follow-ups outlive it.
CHANGES_ALLOWED_WHEN_CANCELLED = frozenset({"state", "assignee_id"})


class WorkspaceError(Exception):
    """A request the workspace rules refuse."""


class BookingCancelledError(WorkspaceError):
    """The booking is cancelled: its workspace content can no longer be changed."""


class NotesConflictError(WorkspaceError):
    """The notes were saved by someone else (another tab) since this text was loaded."""


class ItemIdInUseError(WorkspaceError):
    """The id chosen for a new item already belongs to a different item."""


class TooManyItemsError(WorkspaceError):
    """The workspace already holds the most items of this kind it may."""


class InvalidAssigneeError(WorkspaceError):
    """The assignee is not an active employee who can sign in (or does not exist)."""


class ItemNotFoundError(WorkspaceError):
    """No such item for this caller."""


class InvalidChangeError(WorkspaceError):
    """A change this kind of item does not allow."""


class AgendaChangedError(WorkspaceError):
    """The order sent does not list exactly the agenda's current items."""


class ActionClosedError(WorkspaceError):
    """The booker marked the action item "won't do"; its assignee cannot reopen it."""


# An employee who can use Atrium: the only kind that can be assigned or found by name.
_CAN_SIGN_IN = (Employee.is_active.is_(true()), Employee.password_hash.is_not(None))


@dataclass(frozen=True)
class Person:
    id: uuid.UUID
    name: str
    active: bool


@dataclass(frozen=True)
class ItemView:
    """An item as its booker sees it: with the assignee's name."""

    item: MeetingItem
    assignee: Person | None


@dataclass(frozen=True)
class AssignedAction:
    """An action item as its assignee sees it. Deliberately not the whole item row:
    only what the assignee was approved to see, plus whether the booking is theirs."""

    id: uuid.UUID
    text: str
    state: str
    due_on: date | None
    done_at: datetime | None
    meeting_title: str
    meeting_start_at: datetime
    room_name: str
    booked_by: str
    booking_id: uuid.UUID | None  # set only when the assignee is also the booker


@dataclass(frozen=True)
class DelegatedAction:
    """An action item in one of the caller's own bookings, assigned to someone else."""

    item: MeetingItem
    assignee: Person
    meeting_title: str
    meeting_start_at: datetime
    room_name: str


def _is_cancelled(booking: Booking) -> bool:
    return booking.status == BookingStatus.CANCELLED


async def _lock_workspace(db: AsyncSession, booking_id: uuid.UUID) -> MeetingWorkspace:
    """The booking's workspace row, created if this is its first write, and locked.

    The lock makes the writes of one workspace take turns, which keeps the item limit
    and the positions right when two requests arrive together.
    """
    await db.execute(
        insert(MeetingWorkspace).values(booking_id=booking_id).on_conflict_do_nothing()
    )
    return (
        await db.execute(
            select(MeetingWorkspace)
            .where(MeetingWorkspace.booking_id == booking_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def _person(employee_id: uuid.UUID | None, name: str | None, active: bool | None) -> Person | None:
    if employee_id is None or name is None:
        return None
    return Person(id=employee_id, name=name, active=bool(active))


_ASSIGNEE_ACTIVE = (Employee.is_active.is_(true()) & Employee.password_hash.is_not(None)).label(
    "assignee_active"
)


async def read_workspace(
    db: AsyncSession, booking: Booking
) -> tuple[MeetingWorkspace | None, list[ItemView]]:
    """The workspace of one of the caller's own bookings. Creates nothing."""
    workspace = await db.get(MeetingWorkspace, booking.id)
    if workspace is None:
        return None, []
    rows = await db.execute(
        select(MeetingItem, Employee.full_name, _ASSIGNEE_ACTIVE)
        .outerjoin(Employee, Employee.id == MeetingItem.assignee_id)
        .where(MeetingItem.booking_id == booking.id)
        .order_by(MeetingItem.position, MeetingItem.created_at, MeetingItem.id)
    )
    return workspace, [
        ItemView(item=item, assignee=_person(item.assignee_id, name, active))
        for item, name, active in rows
    ]


async def item_view(db: AsyncSession, item: MeetingItem) -> ItemView:
    if item.assignee_id is None:
        return ItemView(item=item, assignee=None)
    name, active = (
        await db.execute(
            select(Employee.full_name, _ASSIGNEE_ACTIVE).where(Employee.id == item.assignee_id)
        )
    ).one()
    return ItemView(item=item, assignee=Person(id=item.assignee_id, name=name, active=active))


async def with_content(db: AsyncSession, booking_ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these bookings have anything written in their workspace."""
    if not booking_ids:
        return set()
    has_items = exists().where(MeetingItem.booking_id == MeetingWorkspace.booking_id)
    found = await db.scalars(
        select(MeetingWorkspace.booking_id).where(
            MeetingWorkspace.booking_id.in_(booking_ids),
            or_(MeetingWorkspace.notes != "", has_items),
        )
    )
    return set(found)


async def save_notes(
    db: AsyncSession, booking: Booking, notes: str, base_version: int
) -> MeetingWorkspace:
    """Replace the notes, if base_version is still the version being replaced.

    The same save arriving twice (a retry whose first answer was lost) is recognised
    by its text and answered as saved, without counting a second version.
    """
    if _is_cancelled(booking):
        raise BookingCancelledError
    workspace = await _lock_workspace(db, booking.id)
    if workspace.version != base_version:
        if workspace.version == base_version + 1 and workspace.notes == notes:
            return workspace
        raise NotesConflictError
    workspace.notes = notes
    workspace.version = base_version + 1
    workspace.notes_saved_at = datetime.now(UTC)
    await db.flush()
    return workspace


async def _require_assignable(db: AsyncSession, employee_id: uuid.UUID) -> None:
    found = await db.scalar(select(Employee.id).where(Employee.id == employee_id, *_CAN_SIGN_IN))
    if found is None:
        raise InvalidAssigneeError


async def create_item(
    db: AsyncSession,
    booking: Booking,
    *,
    item_id: uuid.UUID,
    kind: str,
    text: str,
    assignee_id: uuid.UUID | None = None,
    due_on: date | None = None,
) -> tuple[MeetingItem, bool]:
    """Add an item at the end of its list: (item, whether this call created it).

    Sent again with the same id, it returns the item made the first time. An id that
    belongs to anything else (another kind, another workspace) is refused.
    """
    if _is_cancelled(booking):
        raise BookingCancelledError
    await _lock_workspace(db, booking.id)
    existing = await db.get(MeetingItem, item_id)
    if existing is not None:
        if existing.booking_id == booking.id and existing.kind == kind:
            return existing, False
        raise ItemIdInUseError
    in_list = (MeetingItem.booking_id == booking.id, MeetingItem.kind == kind)
    count, last = (
        await db.execute(select(func.count(), func.max(MeetingItem.position)).where(*in_list))
    ).one()
    if count >= MAX_ITEMS_PER_KIND:
        raise TooManyItemsError
    if assignee_id is not None:
        await _require_assignable(db, assignee_id)
    item = MeetingItem(
        id=item_id,
        booking_id=booking.id,
        kind=kind,
        position=0 if last is None else last + 1,
        text=text,
        state=ItemState.OPEN,
        assignee_id=assignee_id,
        due_on=due_on,
    )
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as error:  # the id was taken in another workspace just now
        raise ItemIdInUseError from error
    return item, True


async def update_item(
    db: AsyncSession, booking: Booking, item_id: uuid.UUID, changes: dict[str, object]
) -> MeetingItem:
    """Change an item of this booking's workspace. changes holds only the fields sent."""
    item = await db.scalar(
        select(MeetingItem)
        .where(MeetingItem.id == item_id, MeetingItem.booking_id == booking.id)
        .with_for_update()
    )
    if item is None:
        raise ItemNotFoundError
    if _is_cancelled(booking) and (
        item.kind != ItemKind.ACTION or not set(changes) <= CHANGES_ALLOWED_WHEN_CANCELLED
    ):
        raise BookingCancelledError
    if item.kind != ItemKind.ACTION and changes.keys() & {"assignee_id", "due_on"}:
        raise InvalidChangeError("Only an action item has an owner or a due date.")
    if "state" in changes and changes["state"] not in STATES_BY_KIND[item.kind]:
        raise InvalidChangeError("That state does not apply to this item.")

    if "text" in changes:
        item.text = str(changes["text"])
    if "due_on" in changes:
        item.due_on = changes["due_on"]  # type: ignore[assignment]
    if "assignee_id" in changes and changes["assignee_id"] != item.assignee_id:
        assignee_id = changes["assignee_id"]
        if assignee_id is not None:
            await _require_assignable(db, assignee_id)  # type: ignore[arg-type]
        item.assignee_id = assignee_id  # type: ignore[assignment]
    if "state" in changes and changes["state"] != item.state:
        item.state = str(changes["state"])
        item.done_at = datetime.now(UTC) if item.state == ItemState.DONE else None
    await db.flush()
    return item


async def delete_item(db: AsyncSession, booking: Booking, item_id: uuid.UUID) -> None:
    """Remove an item of this booking's workspace. Removing it twice is harmless."""
    if _is_cancelled(booking):
        raise BookingCancelledError
    # The lock reorder_agenda takes, so that a reorder never finds a row it has just
    # read gone. Only if there is a workspace: deleting nothing creates nothing.
    await db.execute(
        select(MeetingWorkspace.booking_id)
        .where(MeetingWorkspace.booking_id == booking.id)
        .with_for_update()
    )
    await db.execute(
        delete(MeetingItem).where(MeetingItem.id == item_id, MeetingItem.booking_id == booking.id)
    )


async def reorder_agenda(
    db: AsyncSession, booking: Booking, ordered_ids: Sequence[uuid.UUID]
) -> None:
    """Put the agenda in the order given, which must name each current item once."""
    if _is_cancelled(booking):
        raise BookingCancelledError
    # Lock the workspace only if there is one: reordering nothing creates nothing.
    await db.execute(
        select(MeetingWorkspace.booking_id)
        .where(MeetingWorkspace.booking_id == booking.id)
        .with_for_update()
    )
    items = list(
        await db.scalars(
            select(MeetingItem).where(
                MeetingItem.booking_id == booking.id, MeetingItem.kind == ItemKind.AGENDA
            )
        )
    )
    if len(set(ordered_ids)) != len(ordered_ids) or set(ordered_ids) != {i.id for i in items}:
        raise AgendaChangedError
    place = {item_id: position for position, item_id in enumerate(ordered_ids)}
    for item in items:
        item.position = place[item.id]
    await db.flush()


# Open first; then by due date, undated last; then oldest first.
_ACTION_ORDER = (
    case((MeetingItem.state == ItemState.OPEN, 0), else_=1),
    MeetingItem.due_on.asc().nulls_last(),
    MeetingItem.created_at,
    MeetingItem.id,
)


async def assigned_to(
    db: AsyncSession, employee_id: uuid.UUID, item_id: uuid.UUID | None = None
) -> list[AssignedAction]:
    """The action items currently assigned to the employee, and nothing else of the
    meetings they came from. item_id narrows it to one of them."""
    booker = aliased(Employee)
    query = (
        select(
            MeetingItem.id,
            MeetingItem.text,
            MeetingItem.state,
            MeetingItem.due_on,
            MeetingItem.done_at,
            Booking.title,
            Booking.start_at,
            Room.name,
            booker.full_name,
            case((Booking.employee_id == employee_id, Booking.id), else_=None),
        )
        .join(Booking, Booking.id == MeetingItem.booking_id)
        .join(Room, Room.id == Booking.room_id)
        .join(booker, booker.id == Booking.employee_id)
        .where(MeetingItem.kind == ItemKind.ACTION, MeetingItem.assignee_id == employee_id)
        .order_by(*_ACTION_ORDER)
        .limit(ACTION_LIST_LIMIT)
    )
    if item_id is not None:
        query = query.where(MeetingItem.id == item_id)
    return [AssignedAction(*row) for row in await db.execute(query)]


async def set_own_status(
    db: AsyncSession, employee_id: uuid.UUID, item_id: uuid.UUID, state: str
) -> None:
    """Mark an action item assigned to the employee done or open again.

    One UPDATE whose WHERE names the employee as the current assignee: an item that
    was reassigned, belongs to someone else or does not exist changes nothing, and all
    three are reported the same way.
    """
    mine = (
        MeetingItem.id == item_id,
        MeetingItem.kind == ItemKind.ACTION,
        MeetingItem.assignee_id == employee_id,
    )
    changed = await db.scalar(
        update(MeetingItem)
        .where(*mine, MeetingItem.state.in_((ItemState.OPEN, ItemState.DONE)))
        .values(
            state=state,
            done_at=case(
                (MeetingItem.state == state, MeetingItem.done_at),
                else_=func.now() if state == ItemState.DONE else None,
            ),
        )
        .returning(MeetingItem.id)
    )
    if changed is None:
        if await db.scalar(select(MeetingItem.id).where(*mine)) is not None:
            raise ActionClosedError
        raise ItemNotFoundError


async def assigned_by(db: AsyncSession, employee_id: uuid.UUID) -> list[DelegatedAction]:
    """Action items in the employee's own bookings that someone else owns."""
    rows = await db.execute(
        select(
            MeetingItem,
            Employee.full_name,
            _ASSIGNEE_ACTIVE,
            Booking.title,
            Booking.start_at,
            Room.name,
        )
        .join(Booking, Booking.id == MeetingItem.booking_id)
        .join(Room, Room.id == Booking.room_id)
        .join(Employee, Employee.id == MeetingItem.assignee_id)
        .where(
            Booking.employee_id == employee_id,
            MeetingItem.kind == ItemKind.ACTION,
            MeetingItem.assignee_id != employee_id,
        )
        .order_by(*_ACTION_ORDER)
        .limit(ACTION_LIST_LIMIT)
    )
    return [
        DelegatedAction(
            item=item,
            assignee=Person(id=item.assignee_id, name=name, active=active),
            meeting_title=title,
            meeting_start_at=start_at,
            room_name=room_name,
        )
        for item, name, active, title, start_at, room_name in rows
    ]


def searchable(query: str) -> str | None:
    """The query as it will be searched, or None if it says too little to search for."""
    query = " ".join(query.split())
    if len(query) > EMPLOYEE_SEARCH_MAX_LENGTH:
        return None
    # No name contains a control character, and PostgreSQL refuses a NUL in text: such a
    # query is turned away here, before it is counted or reaches the database.
    if not query.isprintable():
        return None
    if sum(character.isalnum() for character in query) < EMPLOYEE_SEARCH_MIN_CHARACTERS:
        return None
    return query


async def search_employees(db: AsyncSession, query: str) -> list[tuple[uuid.UUID, str]]:
    """Up to eight employees who can sign in and whose name has a word starting with
    the query: (id, name), by name. Nothing else about anyone is read."""
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    name = Employee.full_name
    rows = await db.execute(
        select(Employee.id, name)
        .where(
            *_CAN_SIGN_IN,
            or_(
                name.ilike(f"{escaped}%", escape="\\"),
                name.ilike(f"% {escaped}%", escape="\\"),
                name.ilike(f"%-{escaped}%", escape="\\"),
            ),
        )
        .order_by(func.lower(name), Employee.id)
        .limit(EMPLOYEE_SEARCH_LIMIT)
    )
    return [(employee_id, full_name) for employee_id, full_name in rows]
