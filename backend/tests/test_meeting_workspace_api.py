"""Meeting Workspace API (migration 0013): what each kind of caller can and cannot do.

Every rule is checked by calling the API directly with a real session, never through
the page: the booker's access, the 404 everyone else gets (an Office Administrator and
an item's assignee included), what an assignee is shown, reassignment, deactivation,
cancellation, version conflicts, repeated requests, and the name search with its limit.
"""

import asyncio
import logging
import uuid
from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import meetings as meetings_service
from app.auth import throttle
from app.models import Booking, Employee, MeetingItem, MeetingWorkspace
from app.rooms import HQ_ROOM_NAME
from tests.conftest import BookingFactory, ClientFactory, EmployeeFactory, at, base_day
from tests.test_admin_api import make_admin

API = "/api/v1"
SECRET_NOTES = "Salary bands: confidential-zebra-7731"
SECRET_AGENDA = "Reorganisation plan quiet-heron-5512"
SECRET_DECISION = "Close the Basra office amber-lynx-9043"
OTHER_ACTION = "Call the auditor about violet-otter-2288"


def new_id() -> str:
    return str(uuid.uuid4())


def workspace(booking: Booking | str) -> str:
    return f"{API}/bookings/{getattr(booking, 'id', booking)}/workspace"


async def add(http: AsyncClient, booking: Booking, kind: str, text_: str, **extra: object) -> dict:
    response = await http.post(
        f"{workspace(booking)}/items", json={"id": new_id(), "kind": kind, "text": text_, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def counts(db: AsyncSession) -> tuple[int, int]:
    return (
        await db.scalar(select(func.count()).select_from(MeetingWorkspace)),
        await db.scalar(select(func.count()).select_from(MeetingItem)),
    )


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email="layla@example.com", full_name="Layla Hassan")


@pytest.fixture
async def omar(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email="omar@example.com", full_name="Omar Farouk")


@pytest.fixture
async def sara(make_employee: EmployeeFactory) -> Employee:
    return await make_employee(email="sara@example.com", full_name="Sara Al-Mutairi")


@pytest.fixture
async def admin(make_employee: EmployeeFactory, db: AsyncSession) -> Employee:
    return await make_admin(make_employee, db)


@pytest.fixture
async def as_layla(make_client: ClientFactory, layla: Employee) -> AsyncClient:
    return await make_client(logged_in_as=layla.email)


@pytest.fixture
async def as_omar(make_client: ClientFactory, omar: Employee) -> AsyncClient:
    return await make_client(logged_in_as=omar.email)


@pytest.fixture
async def as_sara(make_client: ClientFactory, sara: Employee) -> AsyncClient:
    return await make_client(logged_in_as=sara.email)


@pytest.fixture
async def as_admin(make_client: ClientFactory, admin: Employee) -> AsyncClient:
    return await make_client(logged_in_as=admin.email)


@pytest.fixture
async def booking(make_booking: BookingFactory, layla: Employee) -> Booking:
    return await make_booking(layla, at(10), at(11), title="Quarterly planning")


@pytest.fixture
async def filled(as_layla: AsyncClient, booking: Booking, sara: Employee) -> dict[str, dict]:
    """Layla's workspace with something of every kind, one action assigned to Sara."""
    saved = await as_layla.put(
        f"{workspace(booking)}/notes", json={"notes": SECRET_NOTES, "base_version": 0}
    )
    assert saved.status_code == 200, saved.text
    return {
        "agenda": await add(as_layla, booking, "agenda", SECRET_AGENDA),
        "decision": await add(as_layla, booking, "decision", SECRET_DECISION),
        "saras": await add(
            as_layla, booking, "action", "Send the minutes", assignee_id=str(sara.id)
        ),
        "other": await add(as_layla, booking, "action", OTHER_ACTION),
    }


# --- The booker -----------------------------------------------------------------


async def test_reading_a_workspace_that_was_never_written_creates_nothing(
    as_layla: AsyncClient, booking: Booking, db: AsyncSession
) -> None:
    response = await as_layla.get(workspace(booking))

    assert response.status_code == 200
    body = response.json()
    assert (body["notes"], body["notes_version"], body["notes_saved_at"]) == ("", 0, None)
    assert (body["agenda"], body["decisions"], body["actions"]) == ([], [], [])
    assert body["editable"] is True
    assert body["booking"]["title"] == "Quarterly planning"
    assert await counts(db) == (0, 0)
    mine = (await as_layla.get(f"{API}/bookings/mine")).json()
    assert [b["has_workspace"] for b in mine] == [False]


async def test_the_booker_writes_and_reads_back_everything(
    as_layla: AsyncClient, booking: Booking, sara: Employee, filled: dict[str, dict]
) -> None:
    body = (await as_layla.get(workspace(booking))).json()

    assert body["notes"] == SECRET_NOTES
    assert body["notes_version"] == 1
    assert body["notes_saved_at"] is not None
    assert [i["text"] for i in body["agenda"]] == [SECRET_AGENDA]
    assert [i["text"] for i in body["decisions"]] == [SECRET_DECISION]
    assert [i["text"] for i in body["actions"]] == ["Send the minutes", OTHER_ACTION]
    assert body["actions"][0]["assignee"] == {
        "id": str(sara.id),
        "name": "Sara Al-Mutairi",
        "active": True,
    }
    assert body["actions"][1]["assignee"] is None
    assert set(body["actions"][0]) == {
        "id", "kind", "text", "state", "created_at", "done_at", "due_on", "assignee",
    }  # fmt: skip
    mine = (await as_layla.get(f"{API}/bookings/mine")).json()
    assert [b["has_workspace"] for b in mine] == [True]
    details = (await as_layla.get(f"{API}/bookings/{booking.id}")).json()
    assert details["has_workspace"] is True


async def test_the_booker_edits_ticks_reorders_and_deletes(
    as_layla: AsyncClient, booking: Booking
) -> None:
    first = await add(as_layla, booking, "agenda", "  Budget  ")
    second = await add(as_layla, booking, "agenda", "Hiring")
    third = await add(as_layla, booking, "agenda", "Office move")
    assert first["text"] == "Budget"  # trimmed
    items = f"{workspace(booking)}/items"

    ticked = await as_layla.patch(f"{items}/{first['id']}", json={"state": "done"})
    assert ticked.status_code == 200
    assert ticked.json()["state"] == "done" and ticked.json()["done_at"] is not None
    unticked = await as_layla.patch(f"{items}/{first['id']}", json={"state": "open"})
    assert (unticked.json()["state"], unticked.json()["done_at"]) == ("open", None)
    renamed = await as_layla.patch(f"{items}/{second['id']}", json={"text": "Hiring plan"})
    assert renamed.json()["text"] == "Hiring plan"

    order = [third["id"], first["id"], second["id"]]
    assert (
        await as_layla.put(f"{workspace(booking)}/agenda-order", json={"ids": order})
    ).status_code == 204
    assert [i["id"] for i in (await as_layla.get(workspace(booking))).json()["agenda"]] == order

    assert (await as_layla.delete(f"{items}/{first['id']}")).status_code == 204
    assert (await as_layla.delete(f"{items}/{first['id']}")).status_code == 204  # repeatable
    left = (await as_layla.get(workspace(booking))).json()["agenda"]
    assert [i["text"] for i in left] == ["Office move", "Hiring plan"]


async def test_an_order_that_is_not_exactly_the_agenda_is_refused(
    as_layla: AsyncClient, booking: Booking
) -> None:
    first = await add(as_layla, booking, "agenda", "One")
    second = await add(as_layla, booking, "agenda", "Two")
    url = f"{workspace(booking)}/agenda-order"

    for ids in ([first["id"]], [first["id"], first["id"]], [first["id"], second["id"], new_id()]):
        assert (await as_layla.put(url, json={"ids": ids})).status_code == 409
    agenda = (await as_layla.get(workspace(booking))).json()["agenda"]
    assert [i["text"] for i in agenda] == ["One", "Two"]


async def test_an_action_item_takes_an_owner_a_date_and_three_states(
    as_layla: AsyncClient, booking: Booking, sara: Employee, omar: Employee
) -> None:
    item = await add(
        as_layla, booking, "action", "Draft the plan", assignee_id=str(sara.id),
        due_on=str(base_day()),
    )  # fmt: skip
    url = f"{workspace(booking)}/items/{item['id']}"
    assert item["due_on"] == str(base_day())

    dropped = await as_layla.patch(url, json={"state": "dropped"})
    assert (dropped.json()["state"], dropped.json()["done_at"]) == ("dropped", None)
    changed = await as_layla.patch(
        url, json={"assignee_id": str(omar.id), "due_on": None, "state": "open"}
    )
    assert changed.json()["assignee"]["name"] == "Omar Farouk"
    assert changed.json()["due_on"] is None
    unassigned = await as_layla.patch(url, json={"assignee_id": None})
    assert unassigned.json()["assignee"] is None


@pytest.mark.parametrize(
    ("kind", "change"),
    [
        ("decision", {"state": "done"}),
        ("agenda", {"state": "dropped"}),
        ("agenda", {"due_on": "2027-01-10"}),
        ("decision", {"assignee_id": None}),
    ],
)
async def test_a_change_that_does_not_fit_the_kind_is_refused(
    as_layla: AsyncClient, booking: Booking, kind: str, change: dict
) -> None:
    item = await add(as_layla, booking, kind, "Something")

    response = await as_layla.patch(f"{workspace(booking)}/items/{item['id']}", json=change)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "agenda", "text": "   "},
        {"kind": "agenda", "text": "x" * 501},
        {"kind": "agenda", "text": "nul\x00byte"},
        {"kind": "note", "text": "Unknown kind"},
        {"kind": "agenda", "text": "With a date", "due_on": "2027-01-10"},
        {"kind": "decision", "text": "With an owner", "assignee_id": str(uuid.uuid4())},
        {"kind": "agenda", "text": "Extra field", "booking_id": str(uuid.uuid4())},
        {"kind": "action", "text": "Bad owner id", "assignee_id": "not-a-uuid"},
    ],
)
async def test_an_invalid_new_item_writes_nothing(
    as_layla: AsyncClient, booking: Booking, db: AsyncSession, body: dict
) -> None:
    response = await as_layla.post(f"{workspace(booking)}/items", json={"id": new_id(), **body})

    assert response.status_code == 422
    assert await counts(db) == (0, 0)


async def test_an_empty_or_null_change_is_refused(as_layla: AsyncClient, booking: Booking) -> None:
    item = await add(as_layla, booking, "agenda", "Topic")
    url = f"{workspace(booking)}/items/{item['id']}"

    for body in ({}, {"text": None}, {"state": None}, {"kind": "action"}):
        assert (await as_layla.patch(url, json=body)).status_code == 422


async def test_at_most_a_hundred_items_of_a_kind(
    as_layla: AsyncClient, booking: Booking, db: AsyncSession
) -> None:
    await add(as_layla, booking, "agenda", "First")
    db.add_all(
        MeetingItem(id=uuid.uuid4(), booking_id=booking.id, kind="agenda", position=n, text="T")
        for n in range(1, 100)
    )
    await db.commit()

    refused = await as_layla.post(
        f"{workspace(booking)}/items", json={"id": new_id(), "kind": "agenda", "text": "One more"}
    )

    assert refused.status_code == 409
    await add(as_layla, booking, "decision", "Another kind still fits")


# --- Notes: versions and repeats ---------------------------------------------------


async def test_a_stale_notes_save_is_refused_and_changes_nothing(
    as_layla: AsyncClient, booking: Booking
) -> None:
    url = f"{workspace(booking)}/notes"
    first = await as_layla.put(url, json={"notes": "From tab one", "base_version": 0})
    assert first.json()["notes_version"] == 1

    stale = await as_layla.put(url, json={"notes": "From tab two", "base_version": 0})

    assert stale.status_code == 409
    body = (await as_layla.get(workspace(booking))).json()
    assert (body["notes"], body["notes_version"]) == ("From tab one", 1)
    # With the current version the second tab may overwrite deliberately.
    kept = await as_layla.put(url, json={"notes": "From tab two", "base_version": 1})
    assert kept.json()["notes_version"] == 2


async def test_the_same_save_sent_twice_is_saved_once(
    as_layla: AsyncClient, booking: Booking
) -> None:
    url = f"{workspace(booking)}/notes"
    body = {"notes": "Typed once", "base_version": 0}

    first = await as_layla.put(url, json=body)
    again = await as_layla.put(url, json=body)

    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    assert (await as_layla.get(workspace(booking))).json()["notes_version"] == 1


@pytest.mark.parametrize(
    "body",
    [
        {"notes": "x" * 20_001, "base_version": 0},
        {"notes": "nul\x00", "base_version": 0},
        {"notes": "No version"},
        {"notes": "Negative", "base_version": -1},
        {"notes": None, "base_version": 0},
    ],
)
async def test_invalid_notes_write_nothing(
    as_layla: AsyncClient, booking: Booking, db: AsyncSession, body: dict
) -> None:
    response = await as_layla.put(f"{workspace(booking)}/notes", json=body)

    assert response.status_code == 422
    assert await counts(db) == (0, 0)


async def test_notes_keep_exactly_what_was_typed(as_layla: AsyncClient, booking: Booking) -> None:
    typed = "  Line one\n\n\tعربي 🙂 trailing  \n"
    await as_layla.put(f"{workspace(booking)}/notes", json={"notes": typed, "base_version": 0})

    assert (await as_layla.get(workspace(booking))).json()["notes"] == typed


# --- Repeated and clashing creations -------------------------------------------------


async def test_creating_the_same_item_twice_makes_one_item(
    as_layla: AsyncClient, booking: Booking, db: AsyncSession
) -> None:
    body = {"id": new_id(), "kind": "decision", "text": "Go ahead"}
    url = f"{workspace(booking)}/items"

    first = await as_layla.post(url, json=body)
    again = await as_layla.post(url, json=body)

    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert await counts(db) == (1, 1)
    as_other_kind = await as_layla.post(url, json={**body, "kind": "agenda"})
    assert as_other_kind.status_code == 409


async def test_an_id_from_someone_elses_workspace_cannot_be_taken_or_touched(
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    booking: Booking,
    filled: dict[str, dict],
    make_booking: BookingFactory,
    omar: Employee,
    db: AsyncSession,
) -> None:
    omars = await make_booking(omar, at(12), at(13), title="Omar's meeting")
    theirs = filled["agenda"]["id"]
    before = await counts(db)

    taken = await as_omar.post(
        f"{workspace(omars)}/items", json={"id": theirs, "kind": "agenda", "text": "Mine now"}
    )
    patched = await as_omar.patch(f"{workspace(omars)}/items/{theirs}", json={"text": "Changed"})
    deleted = await as_omar.delete(f"{workspace(omars)}/items/{theirs}")

    assert (taken.status_code, patched.status_code, deleted.status_code) == (409, 404, 204)
    assert await counts(db) == before  # not even Omar's workspace row was created
    agenda = (await as_layla.get(workspace(booking))).json()["agenda"]
    assert [i["text"] for i in agenda] == [SECRET_AGENDA]


# --- Everyone who is not the booker ---------------------------------------------------


def booker_requests(booking_id: object, item_id: str) -> list[tuple[str, str, dict | None]]:
    base = workspace(str(booking_id))
    return [
        ("GET", base, None),
        ("PUT", f"{base}/notes", {"notes": "Overwritten", "base_version": 1}),
        ("POST", f"{base}/items", {"id": new_id(), "kind": "agenda", "text": "Injected"}),
        ("PATCH", f"{base}/items/{item_id}", {"text": "Changed"}),
        ("PATCH", f"{base}/items/{item_id}", {"assignee_id": None}),
        ("DELETE", f"{base}/items/{item_id}", None),
        ("PUT", f"{base}/agenda-order", {"ids": []}),
    ]


@pytest.mark.parametrize("who", ["other employee", "administrator", "assignee"])
async def test_nobody_but_the_booker_reaches_a_workspace(
    who: str,
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    as_admin: AsyncClient,
    as_sara: AsyncClient,
    booking: Booking,
    filled: dict[str, dict],
) -> None:
    """Each booker route, called directly: the same 404, word for word, as for a
    booking that does not exist, and nothing in the workspace changes."""
    http = {"other employee": as_omar, "administrator": as_admin, "assignee": as_sara}[who]
    before = (await as_layla.get(workspace(booking))).json()

    for item in ("saras", "agenda"):
        real = booker_requests(booking.id, filled[item]["id"])
        missing = booker_requests(uuid.uuid4(), filled[item]["id"])
        for (method, url, body), (_, missing_url, _) in zip(real, missing, strict=True):
            response = await http.request(method, url, json=body)
            nothing_there = await http.request(method, missing_url, json=body)
            assert response.status_code == 404, (who, method, url)
            assert response.json() == nothing_there.json() == {"detail": "Booking not found"}
            assert SECRET_NOTES not in response.text

    assert (await as_layla.get(workspace(booking))).json() == before


async def test_every_route_needs_a_session(
    client: AsyncClient, booking: Booking, filled: dict[str, dict]
) -> None:
    requests = [
        *booker_requests(booking.id, filled["saras"]["id"]),
        ("GET", f"{API}/action-items/assigned-to-me", None),
        ("GET", f"{API}/action-items/assigned-by-me", None),
        ("PATCH", f"{API}/action-items/{filled['saras']['id']}/status", {"state": "done"}),
        ("GET", f"{API}/employees/search?q=sa", None),
    ]
    for method, url, body in requests:
        response = await client.request(method, url, json=body)
        assert response.status_code == 401, (method, url)


async def test_the_admin_area_shows_nothing_of_a_workspace(
    as_admin: AsyncClient, filled: dict[str, dict], db: AsyncSession
) -> None:
    for path in ("bookings", "bookings?q=Quarterly", "audit"):
        response = await as_admin.get(f"{API}/admin/{path}")
        assert response.status_code == 200
        for secret in (SECRET_NOTES, SECRET_AGENDA, SECRET_DECISION, OTHER_ACTION, "minutes"):
            assert secret not in response.text
        assert "has_workspace" not in response.text
    assert await db.scalar(text("SELECT count(*) FROM admin_audit")) == 0
    assert await db.scalar(text("SELECT count(*) FROM calendar_sync")) == 0


async def test_an_admin_cancelling_the_booking_still_cannot_read_its_workspace(
    as_admin: AsyncClient, as_layla: AsyncClient, booking: Booking, filled: dict[str, dict]
) -> None:
    cancelled = await as_admin.post(
        f"{API}/admin/bookings/{booking.id}/cancel", json={"reason": "Office closed"}
    )
    assert cancelled.status_code == 200, cancelled.text

    assert (await as_admin.get(workspace(booking))).status_code == 404
    assert (await as_layla.get(workspace(booking))).json()["notes"] == SECRET_NOTES


# --- The assignee --------------------------------------------------------------------


async def test_an_assignee_sees_their_item_and_the_approved_meeting_facts_only(
    as_sara: AsyncClient, filled: dict[str, dict]
) -> None:
    response = await as_sara.get(f"{API}/action-items/assigned-to-me")

    assert response.status_code == 200
    (item,) = response.json()
    assert item == {
        "id": filled["saras"]["id"],
        "text": "Send the minutes",
        "state": "open",
        "due_on": None,
        "done_at": None,
        "meeting": {
            "title": "Quarterly planning",
            "date": str(base_day()),
            "room_name": HQ_ROOM_NAME,
            "booked_by": "Layla Hassan",
        },
        "booking_id": None,
    }
    for secret in (SECRET_NOTES, SECRET_AGENDA, SECRET_DECISION, OTHER_ACTION):
        assert secret not in response.text


async def test_each_assignee_sees_only_their_own_items(
    as_layla: AsyncClient,
    as_sara: AsyncClient,
    as_omar: AsyncClient,
    booking: Booking,
    omar: Employee,
    layla: Employee,
    filled: dict[str, dict],
) -> None:
    await add(as_layla, booking, "action", "Book the venue", assignee_id=str(omar.id))
    await add(as_layla, booking, "action", "Write the summary", assignee_id=str(layla.id))
    url = f"{API}/action-items/assigned-to-me"

    assert [i["text"] for i in (await as_sara.get(url)).json()] == ["Send the minutes"]
    assert [i["text"] for i in (await as_omar.get(url)).json()] == ["Book the venue"]
    (own,) = (await as_layla.get(url)).json()
    assert own["text"] == "Write the summary"
    assert own["booking_id"] == str(booking.id)  # the booker may open their own meeting


async def test_an_assignee_marks_their_item_done_and_open_again(
    as_sara: AsyncClient, as_layla: AsyncClient, booking: Booking, filled: dict[str, dict]
) -> None:
    url = f"{API}/action-items/{filled['saras']['id']}/status"

    done = await as_sara.patch(url, json={"state": "done"})

    assert done.status_code == 200
    assert done.json()["state"] == "done" and done.json()["done_at"] is not None
    assert set(done.json()) == {"id", "text", "state", "due_on", "done_at", "meeting", "booking_id"}
    seen_by_booker = (await as_layla.get(workspace(booking))).json()["actions"][0]
    assert seen_by_booker["state"] == "done"
    reopened = await as_sara.patch(url, json={"state": "open"})
    assert (reopened.json()["state"], reopened.json()["done_at"]) == ("open", None)


@pytest.mark.parametrize(
    "body",
    [
        {"state": "dropped"},
        {"state": "done", "text": "Rewritten"},
        {"state": "done", "due_on": "2030-01-01"},
        {"state": "done", "assignee_id": None},
        {"text": "Rewritten"},
        {},
    ],
)
async def test_an_assignee_can_change_nothing_but_open_or_done(
    as_sara: AsyncClient, as_layla: AsyncClient, booking: Booking, filled: dict, body: dict
) -> None:
    before = (await as_layla.get(workspace(booking))).json()

    response = await as_sara.patch(f"{API}/action-items/{filled['saras']['id']}/status", json=body)

    assert response.status_code == 422
    assert (await as_layla.get(workspace(booking))).json() == before


async def test_a_guessed_id_reaches_nobody_elses_item(
    as_sara: AsyncClient,
    as_omar: AsyncClient,
    as_admin: AsyncClient,
    as_layla: AsyncClient,
    booking: Booking,
    filled: dict[str, dict],
) -> None:
    """Someone else's action, an unassigned action, an agenda item and an id that does
    not exist all answer alike, and nothing changes."""
    before = (await as_layla.get(workspace(booking))).json()
    answers = set()
    for http, item_id in [
        (as_omar, filled["saras"]["id"]),
        (as_admin, filled["saras"]["id"]),
        (as_sara, filled["other"]["id"]),
        (as_sara, filled["agenda"]["id"]),
        (as_sara, new_id()),
    ]:
        response = await http.patch(f"{API}/action-items/{item_id}/status", json={"state": "done"})
        answers.add((response.status_code, response.text))

    assert answers == {(404, '{"detail":"Action item not found"}')}
    assert (await as_layla.get(workspace(booking))).json() == before


async def test_reassigning_an_item_ends_the_previous_assignees_access_at_once(
    as_layla: AsyncClient,
    as_sara: AsyncClient,
    as_omar: AsyncClient,
    booking: Booking,
    omar: Employee,
    filled: dict[str, dict],
) -> None:
    item_id = filled["saras"]["id"]
    assert len((await as_sara.get(f"{API}/action-items/assigned-to-me")).json()) == 1

    moved = await as_layla.patch(
        f"{workspace(booking)}/items/{item_id}", json={"assignee_id": str(omar.id)}
    )
    assert moved.status_code == 200

    assert (await as_sara.get(f"{API}/action-items/assigned-to-me")).json() == []
    refused = await as_sara.patch(f"{API}/action-items/{item_id}/status", json={"state": "done"})
    assert refused.status_code == 404
    assert [i["id"] for i in (await as_omar.get(f"{API}/action-items/assigned-to-me")).json()] == [
        item_id
    ]
    assert (await as_layla.get(workspace(booking))).json()["actions"][0]["state"] == "open"


async def test_deleting_an_item_removes_it_from_its_assignee(
    as_layla: AsyncClient, as_sara: AsyncClient, booking: Booking, filled: dict[str, dict]
) -> None:
    item_id = filled["saras"]["id"]
    await as_layla.delete(f"{workspace(booking)}/items/{item_id}")

    assert (await as_sara.get(f"{API}/action-items/assigned-to-me")).json() == []
    gone = await as_sara.patch(f"{API}/action-items/{item_id}/status", json={"state": "done"})
    assert gone.status_code == 404


async def test_an_assignee_cannot_reopen_an_item_the_booker_dropped(
    as_layla: AsyncClient, as_sara: AsyncClient, booking: Booking, filled: dict[str, dict]
) -> None:
    item_id = filled["saras"]["id"]
    await as_layla.patch(f"{workspace(booking)}/items/{item_id}", json={"state": "dropped"})

    response = await as_sara.patch(f"{API}/action-items/{item_id}/status", json={"state": "open"})

    assert response.status_code == 409
    (item,) = (await as_sara.get(f"{API}/action-items/assigned-to-me")).json()
    assert item["state"] == "dropped"


# --- Assignees who cannot be assigned, or stop being able to sign in ----------------------


async def test_an_unknown_inactive_or_passwordless_assignee_is_refused_alike(
    as_layla: AsyncClient,
    booking: Booking,
    make_employee: EmployeeFactory,
    db: AsyncSession,
) -> None:
    inactive = await make_employee(email="gone@example.com", full_name="Gone", is_active=False)
    no_password = await make_employee(email="sso@example.com", full_name="No Login", password=None)
    answers = set()

    for assignee in (uuid.uuid4(), inactive.id, no_password.id):
        response = await as_layla.post(
            f"{workspace(booking)}/items",
            json={"id": new_id(), "kind": "action", "text": "Do it", "assignee_id": str(assignee)},
        )
        answers.add((response.status_code, response.text))

    assert answers == {(422, '{"detail":"Choose an active employee."}')}
    # The workspace row the refused request had begun was rolled back with it.
    assert await counts(db) == (0, 0)


async def test_reassigning_to_someone_who_cannot_sign_in_changes_nothing(
    as_layla: AsyncClient,
    booking: Booking,
    sara: Employee,
    make_employee: EmployeeFactory,
    filled: dict[str, dict],
) -> None:
    inactive = await make_employee(email="gone@example.com", full_name="Gone", is_active=False)
    url = f"{workspace(booking)}/items/{filled['saras']['id']}"

    response = await as_layla.patch(url, json={"assignee_id": str(inactive.id), "text": "New"})

    assert response.status_code == 422
    item = (await as_layla.get(workspace(booking))).json()["actions"][0]
    assert (item["text"], item["assignee"]["id"]) == ("Send the minutes", str(sara.id))


async def test_a_deactivated_assignee_keeps_the_item_but_cannot_reach_it(
    as_layla: AsyncClient,
    as_sara: AsyncClient,
    booking: Booking,
    sara: Employee,
    omar: Employee,
    filled: dict[str, dict],
    db: AsyncSession,
) -> None:
    await db.execute(text("UPDATE employees SET is_active = false WHERE id = :id"), {"id": sara.id})
    await db.commit()
    item_id = filled["saras"]["id"]
    url = f"{workspace(booking)}/items/{item_id}"

    assert (await as_sara.get(f"{API}/action-items/assigned-to-me")).status_code == 401
    assert (
        await as_sara.patch(f"{API}/action-items/{item_id}/status", json={"state": "done"})
    ).status_code == 401

    shown = (await as_layla.get(workspace(booking))).json()["actions"][0]
    assert shown["assignee"] == {"id": str(sara.id), "name": "Sara Al-Mutairi", "active": False}
    (delegated,) = (await as_layla.get(f"{API}/action-items/assigned-by-me")).json()
    assert delegated["assignee"]["active"] is False
    # The booker can still edit the item as it is, and hand it to someone else.
    assert (await as_layla.patch(url, json={"text": "Send the minutes today"})).status_code == 200
    moved = await as_layla.patch(url, json={"assignee_id": str(omar.id)})
    assert moved.json()["assignee"]["active"] is True


# --- Assigned by me -------------------------------------------------------------------


async def test_assigned_by_me_lists_other_peoples_items_in_my_bookings_only(
    as_layla: AsyncClient,
    as_omar: AsyncClient,
    as_sara: AsyncClient,
    as_admin: AsyncClient,
    booking: Booking,
    layla: Employee,
    sara: Employee,
    omar: Employee,
    make_booking: BookingFactory,
    filled: dict[str, dict],
) -> None:
    await add(as_layla, booking, "action", "My own task", assignee_id=str(layla.id))
    omars = await make_booking(omar, at(12), at(13), title="Omar's meeting")
    await add(as_omar, omars, "action", "From Omar to Sara", assignee_id=str(sara.id))
    url = f"{API}/action-items/assigned-by-me"

    (item,) = (await as_layla.get(url)).json()

    assert item == {
        "id": filled["saras"]["id"],
        "text": "Send the minutes",
        "state": "open",
        "due_on": None,
        "done_at": None,
        "assignee": {"id": str(sara.id), "name": "Sara Al-Mutairi", "active": True},
        "booking_id": str(booking.id),
        "meeting_title": "Quarterly planning",
        "meeting_date": str(base_day()),
        "room_name": HQ_ROOM_NAME,
    }
    assert [i["text"] for i in (await as_omar.get(url)).json()] == ["From Omar to Sara"]
    assert (await as_sara.get(url)).json() == []
    assert (await as_admin.get(url)).json() == []


async def test_action_lists_put_open_items_first_then_by_due_date(
    as_layla: AsyncClient, as_sara: AsyncClient, booking: Booking, sara: Employee
) -> None:
    async def assign(text_: str, due: int | None) -> dict:
        extra = {"due_on": str(base_day() + timedelta(days=due))} if due is not None else {}
        return await add(as_layla, booking, "action", text_, assignee_id=str(sara.id), **extra)

    await assign("No date", None)
    await assign("Later", 9)
    finished = await assign("Finished", 1)
    await assign("Sooner", 2)
    await as_sara.patch(f"{API}/action-items/{finished['id']}/status", json={"state": "done"})
    expected = ["Sooner", "Later", "No date", "Finished"]

    mine = (await as_sara.get(f"{API}/action-items/assigned-to-me")).json()
    theirs = (await as_layla.get(f"{API}/action-items/assigned-by-me")).json()

    assert [i["text"] for i in mine] == expected
    assert [i["text"] for i in theirs] == expected


# --- A cancelled booking -----------------------------------------------------------------


async def test_a_cancelled_bookings_workspace_is_kept_and_only_follow_ups_can_change(
    as_layla: AsyncClient,
    as_sara: AsyncClient,
    booking: Booking,
    omar: Employee,
    filled: dict[str, dict],
) -> None:
    assert (await as_layla.delete(f"{API}/bookings/{booking.id}")).status_code == 200
    base = workspace(booking)
    before = (await as_layla.get(base)).json()
    assert before["editable"] is False
    assert before["booking"]["status"] == "cancelled"
    assert before["notes"] == SECRET_NOTES
    action = f"{base}/items/{filled['saras']['id']}"

    refused = [
        await as_layla.put(f"{base}/notes", json={"notes": "After", "base_version": 1}),
        await as_layla.post(f"{base}/items", json={"id": new_id(), "kind": "action", "text": "N"}),
        await as_layla.patch(f"{base}/items/{filled['agenda']['id']}", json={"state": "done"}),
        await as_layla.patch(f"{base}/items/{filled['decision']['id']}", json={"text": "Other"}),
        await as_layla.patch(action, json={"text": "Reworded"}),
        await as_layla.patch(action, json={"due_on": "2027-02-01"}),
        await as_layla.delete(action),
        await as_layla.put(f"{base}/agenda-order", json={"ids": [filled["agenda"]["id"]]}),
    ]
    assert [r.status_code for r in refused] == [409] * len(refused)
    assert (await as_layla.get(base)).json() == before

    done = await as_sara.patch(
        f"{API}/action-items/{filled['saras']['id']}/status", json={"state": "done"}
    )
    assert done.status_code == 200
    moved = await as_layla.patch(action, json={"assignee_id": str(omar.id), "state": "open"})
    assert moved.status_code == 200
    assert moved.json()["assignee"]["name"] == "Omar Farouk"
    listed = (await as_layla.get(f"{API}/bookings/mine?scope=past")).json()
    assert [b["has_workspace"] for b in listed] == [True]


async def test_an_ended_bookings_workspace_stays_fully_editable(
    as_layla: AsyncClient, make_booking: BookingFactory, layla: Employee
) -> None:
    ended = await make_booking(layla, at(9, day=-30), at(10, day=-30), title="Last month")

    saved = await as_layla.put(
        f"{workspace(ended)}/notes", json={"notes": "Written afterwards", "base_version": 0}
    )

    assert saved.status_code == 200
    await add(as_layla, ended, "decision", "Recorded later")
    assert (await as_layla.get(workspace(ended))).json()["editable"] is True


# --- Nothing leaves the database -------------------------------------------------------


async def test_workspace_text_is_never_logged(
    as_layla: AsyncClient,
    as_sara: AsyncClient,
    booking: Booking,
    sara: Employee,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    base = workspace(booking)
    await as_layla.put(f"{base}/notes", json={"notes": SECRET_NOTES, "base_version": 0})
    await as_layla.put(f"{base}/notes", json={"notes": SECRET_NOTES + "!", "base_version": 0})
    item = await add(as_layla, booking, "action", OTHER_ACTION, assignee_id=str(sara.id))
    await as_layla.post(
        f"{base}/items", json={"id": new_id(), "kind": "action", "text": SECRET_AGENDA,
                               "assignee_id": str(uuid.uuid4())},
    )  # fmt: skip
    await as_sara.patch(f"{API}/action-items/{item['id']}/status", json={"state": "done"})

    logged = "\n".join(record.getMessage() for record in caplog.records)
    for secret in ("confidential-zebra", "violet-otter", "quiet-heron"):
        assert secret not in logged


# --- The database's own rules -----------------------------------------------------------


@pytest.mark.parametrize(
    ("constraint", "values"),
    [
        ("action_fields_only_on_actions", {"kind": "agenda", "due_on": date(2027, 1, 5)}),
        ("state_valid", {"kind": "decision", "state": "dropped"}),
        ("state_valid", {"kind": "agenda", "state": "dropped"}),
        ("done_at_matches_state", {"kind": "action", "state": "done"}),
        ("kind_valid", {"kind": "note"}),
        ("text_not_blank", {"kind": "agenda", "text": "  "}),
        ("position_valid", {"kind": "agenda", "position": -1}),
    ],
)
async def test_the_database_refuses_an_item_that_breaks_its_rules(
    as_layla: AsyncClient, booking: Booking, db: AsyncSession, constraint: str, values: dict
) -> None:
    await add(as_layla, booking, "agenda", "Makes the workspace row")
    row = {"position": 5, "text": "T", "state": "open", "due_on": None, **values}

    with pytest.raises(IntegrityError) as refused:
        await db.execute(
            text(
                "INSERT INTO meeting_items (id, booking_id, kind, position, text, state, due_on)"
                " VALUES (gen_random_uuid(), :booking, :kind, :position, :text, :state,"
                " CAST(:due_on AS date))"
            ),
            {"booking": booking.id, **row},
        )
    assert constraint in str(refused.value)


async def test_a_booking_with_a_workspace_cannot_be_deleted(
    as_layla: AsyncClient, booking: Booking, filled: dict[str, dict], db: AsyncSession
) -> None:
    booking_id = booking.id
    with pytest.raises(IntegrityError):
        await db.execute(text("DELETE FROM bookings WHERE id = :id"), {"id": booking_id})
    await db.rollback()
    with pytest.raises(IntegrityError):
        await db.execute(
            text("DELETE FROM meeting_workspaces WHERE booking_id = :id"), {"id": booking_id}
        )


# --- Finding an assignee by name ----------------------------------------------------------


@pytest.fixture
async def staff(make_employee: EmployeeFactory, layla: Employee) -> None:
    for n, name in enumerate(
        ["Sara Al-Mutairi", "Sami Rahman", "Salma Idris", "Dana Saleh", "Omar Farouk"]
    ):
        await make_employee(email=f"person{n}@example.com", full_name=name)
    await make_employee(email="left@example.com", full_name="Sabah Gone", is_active=False)
    await make_employee(email="nologin@example.com", full_name="Samir NoLogin", password=None)


async def search(http: AsyncClient, query: str) -> list[str]:
    response = await http.get(f"{API}/employees/search", params={"q": query})
    assert response.status_code == 200, response.text
    return [match["name"] for match in response.json()]


async def test_search_returns_an_id_and_a_name_and_nothing_else(
    as_layla: AsyncClient, staff: None
) -> None:
    response = await as_layla.get(f"{API}/employees/search", params={"q": "om"})

    (match,) = response.json()
    assert set(match) == {"id", "name"}
    assert match["name"] == "Omar Farouk"
    assert "example.com" not in response.text and "role" not in response.text


async def test_search_matches_the_start_of_any_word_of_an_active_employees_name(
    as_layla: AsyncClient, staff: None
) -> None:
    # Sabah (inactive) and Samir (cannot sign in) are never found.
    assert await search(as_layla, "sa") == [
        "Dana Saleh", "Salma Idris", "Sami Rahman", "Sara Al-Mutairi",
    ]  # fmt: skip
    assert await search(as_layla, "SAM") == ["Sami Rahman"]
    assert await search(as_layla, "mut") == ["Sara Al-Mutairi"]
    assert await search(as_layla, "  dana   sal ") == ["Dana Saleh"]
    assert await search(as_layla, "ay") == []  # inside a word, not at its start
    assert await search(as_layla, "la") == ["Layla Hassan"]  # the caller can find themselves
    assert await search(as_layla, "zz") == []


@pytest.mark.parametrize(
    "query", ["", " ", "s", "s ", "%%", "__", "a%", "-- ", "x" * 61, "ab\x00", "sa\x00ra", "ab\x1b"]
)
async def test_a_query_that_says_too_little_is_refused(
    as_layla: AsyncClient, staff: None, query: str
) -> None:
    response = await as_layla.get(f"{API}/employees/search", params={"q": query})

    assert response.status_code == 422


async def test_wildcards_in_a_query_are_ordinary_characters(
    as_layla: AsyncClient, staff: None
) -> None:
    assert await search(as_layla, "s%a") == []
    assert await search(as_layla, "sa_a") == []
    assert await search(as_layla, "sa%") == []


async def test_search_never_returns_more_than_eight(
    as_layla: AsyncClient, make_employee: EmployeeFactory
) -> None:
    for n in range(12):
        await make_employee(email=f"clone{n}@example.com", full_name=f"Zed Person{n:02d}")

    found = await search(as_layla, "ze")

    assert found == [f"Zed Person{n:02d}" for n in range(8)]


async def test_search_is_limited_per_employee(
    as_layla: AsyncClient, as_omar: AsyncClient, staff: None
) -> None:
    for _ in range(throttle.EMPLOYEE_SEARCH_MAX_PER_WINDOW):
        assert (await as_layla.get(f"{API}/employees/search?q=sa")).status_code == 200

    refused = await as_layla.get(f"{API}/employees/search?q=om")

    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) >= 1
    assert "Omar" not in refused.text
    # A refused query that is too short is not what used the allowance up, and
    # another employee has an allowance of their own.
    assert (await as_layla.get(f"{API}/employees/search?q=s")).status_code == 422
    assert await search(as_omar, "da") == ["Dana Saleh"]


async def test_the_search_limit_starts_again_with_a_new_window(
    as_layla: AsyncClient, staff: None, db: AsyncSession
) -> None:
    for _ in range(throttle.EMPLOYEE_SEARCH_MAX_PER_WINDOW + 1):
        await as_layla.get(f"{API}/employees/search?q=sa")
    assert (await as_layla.get(f"{API}/employees/search?q=sa")).status_code == 429

    await db.execute(text("UPDATE login_throttles SET window_start = now() - interval '1 day'"))
    await db.commit()

    assert (await as_layla.get(f"{API}/employees/search?q=sa")).status_code == 200


# --- Found by the independent review (2026-12-31) -----------------------------------


async def test_a_refused_query_costs_nothing_and_a_control_character_is_refused_not_an_error(
    as_layla: AsyncClient, staff: None, db: AsyncSession
) -> None:
    """A NUL byte used to pass validation, be counted, and then fail in PostgreSQL (500)."""
    count = "SELECT coalesce(sum(attempts), 0) FROM login_throttles"
    before = await db.scalar(text(count))  # signing in is counted in the same table
    for query in ("ab\x00", "s", "\x00\x00ab"):
        response = await as_layla.get(f"{API}/employees/search", params={"q": query})
        assert response.status_code == 422, query

    assert await db.scalar(text(count)) == before


async def test_a_status_change_that_loses_a_race_with_reassignment_is_a_404_and_saves_nothing(
    as_sara: AsyncClient,
    filled: dict[str, dict],
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The item is read back before the change is committed. If it is no longer the
    caller's by then, the answer is the ordinary 404 and the change is not kept; it
    used to be committed first and then answered with a 500."""
    item_id = filled["saras"]["id"]
    real = meetings_service.assigned_to

    async def gone(db_, employee_id, only=None):  # noqa: ANN001, ANN202
        return [] if only is not None else await real(db_, employee_id)

    monkeypatch.setattr(meetings_service, "assigned_to", gone)

    response = await as_sara.patch(f"{API}/action-items/{item_id}/status", json={"state": "done"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Action item not found"}
    assert (
        await db.scalar(select(MeetingItem.state).where(MeetingItem.id == uuid.UUID(item_id)))
        == "open"
    )


async def test_deleting_an_item_waits_for_a_reorder_in_progress(
    as_layla: AsyncClient, booking: Booking, engine: AsyncEngine
) -> None:
    """Delete takes the workspace lock that reorder holds, so a reorder never finds
    that a row it read has disappeared under it (which ended as a 500)."""
    first = await add(as_layla, booking, "agenda", "One")
    second = await add(as_layla, booking, "agenda", "Two")

    async with engine.connect() as other:
        await other.execute(
            text("SELECT 1 FROM meeting_workspaces WHERE booking_id = :id FOR UPDATE"),
            {"id": booking.id},
        )
        deleting = asyncio.ensure_future(
            as_layla.delete(f"{workspace(booking)}/items/{first['id']}")
        )
        await asyncio.sleep(0.4)
        assert not deleting.done()  # held behind the lock
        await other.rollback()
    assert (await deleting).status_code == 204

    reordered = await as_layla.put(
        f"{workspace(booking)}/agenda-order", json={"ids": [second["id"]]}
    )
    assert reordered.status_code == 204


async def test_reordering_and_deleting_at_once_never_fails(
    as_layla: AsyncClient, booking: Booking
) -> None:
    for _ in range(5):
        ids = [(await add(as_layla, booking, "agenda", f"Topic {n}"))["id"] for n in range(3)]
        listed = (await as_layla.get(workspace(booking))).json()["agenda"]
        order = [item["id"] for item in reversed(listed)]

        reordered, deleted = await asyncio.gather(
            as_layla.put(f"{workspace(booking)}/agenda-order", json={"ids": order}),
            as_layla.delete(f"{workspace(booking)}/items/{ids[0]}"),
        )

        # Either order is fine: the reorder ran first (204), or it found the agenda changed (409).
        assert reordered.status_code in (204, 409), reordered.text
        assert deleted.status_code == 204
