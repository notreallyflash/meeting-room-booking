"""Office Administrator API (/api/v1/admin, migration 0012): who may call it, what it
changes, and the audit row every change writes. Test database only; Google is off or a
fake.
"""

import asyncio
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api import admin as admin_api
from app.auth.dependencies import get_current_admin
from app.main import app
from app.models import AdminAudit, Booking, Employee
from app.rooms import HQ_ROOM_ID
from tests.conftest import (
    BookingFactory,
    ClientFactory,
    EmployeeFactory,
    RoomFactory,
    SettingsSetter,
    at,
    base_day,
    iso,
)

ADMIN_EMAIL = "office.admin@example.com"
EMPLOYEE_EMAIL = "layla@example.com"


async def make_admin(make_employee: EmployeeFactory, db: AsyncSession) -> Employee:
    """An admin as the operator tool leaves one (the role set directly)."""
    admin = await make_employee(email=ADMIN_EMAIL, full_name="Office Admin")
    await db.execute(text("UPDATE employees SET role = 'admin' WHERE id = :id"), {"id": admin.id})
    await db.commit()
    return admin


@pytest.fixture
async def admin_user(make_employee: EmployeeFactory, db: AsyncSession) -> Employee:
    return await make_admin(make_employee, db)


@pytest.fixture
async def layla(make_employee: EmployeeFactory) -> Employee:
    return await make_employee()


@pytest.fixture
async def as_admin(make_client: ClientFactory, admin_user: Employee) -> AsyncClient:
    return await make_client(ADMIN_EMAIL)


@pytest.fixture
async def as_layla(make_client: ClientFactory, layla: Employee) -> AsyncClient:
    return await make_client(EMPLOYEE_EMAIL)


async def audit_rows(db: AsyncSession) -> list[AdminAudit]:
    return list(
        await db.scalars(
            select(AdminAudit)
            .order_by(AdminAudit.created_at)
            .execution_options(populate_existing=True)
        )
    )


# --- Authorisation ------------------------------------------------------------------------

ADMIN_CALLS = [
    ("GET", "/api/v1/admin/rooms", None),
    ("POST", "/api/v1/admin/rooms", {"name": "X", "capacity": 4}),
    ("PATCH", f"/api/v1/admin/rooms/{HQ_ROOM_ID}", {"capacity": 9}),
    ("POST", f"/api/v1/admin/rooms/{HQ_ROOM_ID}/deactivate", {}),
    ("POST", f"/api/v1/admin/rooms/{HQ_ROOM_ID}/activate", {}),
    ("GET", "/api/v1/admin/bookings", None),
    ("POST", f"/api/v1/admin/bookings/{uuid.uuid4()}/cancel", {"reason": "Office closed"}),
    ("GET", "/api/v1/admin/utilisation?from=2026-12-01&to=2026-12-07", None),
    ("GET", "/api/v1/admin/audit", None),
    ("GET", "/api/v1/admin/policies", None),
]


def test_every_admin_route_requires_the_admin_dependency() -> None:
    """A new /admin route without CurrentAdmin would be open to every employee, and one
    missing from ADMIN_CALLS would not be tested for 401 and 403."""
    routes = [route for route in admin_api.router.routes if isinstance(route, APIRoute)]
    assert routes
    for route in routes:
        calls = {dependency.call for dependency in route.dependant.dependencies}
        assert get_current_admin in calls, route.path
    documented = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if path.startswith("/api/v1/admin")
        for method in operations
    }
    tested = {
        (
            method,
            re.sub(r"/[0-9a-f-]{36}", "/{id}", path.split("?")[0]),
        )
        for method, path, _ in ADMIN_CALLS
    }
    assert {(m, re.sub(r"\{[a-z_]+\}", "{id}", p)) for m, p in documented} == tested


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_CALLS)
async def test_signed_out_gets_401_and_an_employee_403_and_nothing_changes(
    client: AsyncClient,
    as_layla: AsyncClient,
    db: AsyncSession,
    method: str,
    path: str,
    body: object,
) -> None:
    rooms_before = (await db.execute(text("SELECT * FROM rooms ORDER BY id"))).all()

    signed_out = await client.request(method, path, json=body)
    employee = await as_layla.request(method, path, json=body)

    assert signed_out.status_code == 401
    assert employee.status_code == 403
    assert employee.json() == {"detail": "Office Administrators only"}
    assert (await db.execute(text("SELECT * FROM rooms ORDER BY id"))).all() == rooms_before
    assert await audit_rows(db) == []


async def test_me_reports_the_role(as_admin: AsyncClient, as_layla: AsyncClient) -> None:
    assert (await as_admin.get("/api/v1/auth/me")).json()["role"] == "admin"
    assert (await as_layla.get("/api/v1/auth/me")).json()["role"] == "employee"


async def test_a_revoked_role_ends_at_the_next_request(
    as_admin: AsyncClient, admin_user: Employee, db: AsyncSession
) -> None:
    assert (await as_admin.get("/api/v1/admin/rooms")).status_code == 200

    await db.execute(
        text("UPDATE employees SET role = 'employee' WHERE id = :id"), {"id": admin_user.id}
    )
    await db.commit()

    assert (await as_admin.get("/api/v1/admin/rooms")).status_code == 403  # same session


async def test_a_deactivated_admin_is_signed_out(
    as_admin: AsyncClient, admin_user: Employee, db: AsyncSession
) -> None:
    await db.execute(
        text("UPDATE employees SET is_active = false WHERE id = :id"), {"id": admin_user.id}
    )
    await db.commit()
    assert (await as_admin.get("/api/v1/admin/rooms")).status_code == 401


async def test_the_database_refuses_an_unknown_role(db: AsyncSession, layla: Employee) -> None:
    with pytest.raises(DBAPIError, match="ck_employees_role_valid"):
        await db.execute(
            text("UPDATE employees SET role = 'superuser' WHERE id = :id"), {"id": layla.id}
        )
    await db.rollback()


async def test_new_employees_are_ordinary_employees(make_employee: EmployeeFactory) -> None:
    employee = await make_employee(email="new.person@example.com")
    assert employee.role == "employee"


# --- Rooms ----------------------------------------------------------------------------------


async def test_an_admin_lists_every_room_with_upcoming_bookings(
    as_admin: AsyncClient,
    layla: Employee,
    make_room: RoomFactory,
    make_booking: BookingFactory,
) -> None:
    inactive = await make_room(name="Old Store", is_active=False)
    await make_booking(layla, at(9), at(10))
    await make_booking(layla, at(11), at(12), status="cancelled")

    rooms = (await as_admin.get("/api/v1/admin/rooms")).json()

    by_name = {room["name"]: room for room in rooms}
    assert by_name["Old Store"]["is_active"] is False
    assert by_name["Old Store"]["id"] == str(inactive.id)
    assert by_name["Classroom"]["upcoming_bookings"] == 1


async def test_creating_a_room_audits_it_and_employees_can_book_it(
    as_admin: AsyncClient, as_layla: AsyncClient, admin_user: Employee, db: AsyncSession
) -> None:
    created = await as_admin.post(
        "/api/v1/admin/rooms",
        json={
            "name": "  Quiet Corner ",
            "capacity": 2,
            "description": "Two chairs",
            "amenities": ["whiteboard", "display", "display"],
        },
    )

    assert created.status_code == 201, created.text
    room = created.json()
    assert (room["name"], room["capacity"], room["amenities"]) == (
        "Quiet Corner",
        2,
        ["display", "whiteboard"],
    )
    [entry] = await audit_rows(db)
    assert (entry.actor_id, entry.action, entry.target_type, str(entry.target_id)) == (
        admin_user.id,
        "room.create",
        "room",
        room["id"],
    )
    assert entry.detail["name"] == "Quiet Corner"
    assert room["id"] in [r["id"] for r in (await as_layla.get("/api/v1/rooms")).json()]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "classroom", "capacity": 4},  # case-insensitive duplicate of the HQ room
        {"name": "X", "capacity": 0},
        {"name": "X", "capacity": 501},
        {"name": " ", "capacity": 4},
        {"name": "X"},  # capacity is required
        {"name": "X", "capacity": 4, "amenities": ["jacuzzi"]},
        {"name": "X", "capacity": 4, "is_active": False},  # unknown field
        {"name": "X", "capacity": "4"},  # strict
    ],
)
async def test_invalid_rooms_are_refused_and_nothing_is_audited(
    as_admin: AsyncClient, db: AsyncSession, body: dict[str, object]
) -> None:
    response = await as_admin.post("/api/v1/admin/rooms", json=body)
    assert response.status_code in (409, 422), response.text
    assert await audit_rows(db) == []
    assert (await db.scalar(text("SELECT count(*) FROM rooms"))) == 1


async def test_editing_a_room_audits_only_what_changed(
    as_admin: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room(name="Annex", capacity=6, amenities=["display"])

    response = await as_admin.patch(
        f"/api/v1/admin/rooms/{room.id}",
        json={"capacity": 8, "description": "Second floor", "name": "Annex"},
    )

    assert response.status_code == 200, response.text
    assert (response.json()["capacity"], response.json()["description"]) == (8, "Second floor")
    [entry] = await audit_rows(db)
    assert entry.action == "room.update"
    assert entry.detail == {
        "capacity": {"from": 6, "to": 8},
        "description": {"from": None, "to": "Second floor"},
    }


async def test_an_edit_that_changes_nothing_writes_no_audit(
    as_admin: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room(name="Annex", capacity=6)
    response = await as_admin.patch(f"/api/v1/admin/rooms/{room.id}", json={"capacity": 6})
    assert response.status_code == 200
    assert await audit_rows(db) == []


async def test_the_hq_rooms_unknown_capacity_can_be_set_but_never_removed(
    as_admin: AsyncClient, db: AsyncSession
) -> None:
    assert (
        await as_admin.patch(f"/api/v1/admin/rooms/{HQ_ROOM_ID}", json={"capacity": 20})
    ).json()["capacity"] == 20
    removed = await as_admin.patch(f"/api/v1/admin/rooms/{HQ_ROOM_ID}", json={"capacity": None})
    assert removed.status_code == 422
    assert (
        await db.scalar(text("SELECT capacity FROM rooms WHERE id = :id"), {"id": HQ_ROOM_ID}) == 20
    )


@pytest.mark.parametrize(
    ("body", "status"),
    [({}, 422), ({"name": "CLASSROOM"}, 409), ({"amenities": ["sauna"]}, 422)],
)
async def test_bad_edits_are_refused(
    as_admin: AsyncClient, make_room: RoomFactory, db: AsyncSession, body: object, status: int
) -> None:
    room = await make_room(name="Annex")
    assert (await as_admin.patch(f"/api/v1/admin/rooms/{room.id}", json=body)).status_code == status
    assert await audit_rows(db) == []


async def test_an_unknown_room_is_404(as_admin: AsyncClient) -> None:
    response = await as_admin.patch(f"/api/v1/admin/rooms/{uuid.uuid4()}", json={"capacity": 3})
    assert response.status_code == 404


async def test_deactivating_hides_the_room_keeps_its_bookings_and_refuses_new_ones(
    as_admin: AsyncClient,
    as_layla: AsyncClient,
    layla: Employee,
    make_room: RoomFactory,
    make_booking: BookingFactory,
    db: AsyncSession,
) -> None:
    room = await make_room(name="Annex", capacity=6)
    kept = await make_booking(layla, at(9), at(10), room_id=room.id)

    response = await as_admin.post(
        f"/api/v1/admin/rooms/{room.id}/deactivate", json={"reason": "Renovation"}
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False
    assert response.json()["upcoming_bookings"] == 1
    assert room.id not in [r["id"] for r in (await as_layla.get("/api/v1/rooms")).json()]
    status = await db.scalar(text("SELECT status FROM bookings WHERE id = :id"), {"id": kept.id})
    assert status == "confirmed"  # never cancelled or moved
    new = await as_layla.post(
        "/api/v1/bookings",
        json={
            "title": "x",
            "start_at": iso(at(13)),
            "end_at": iso(at(14)),
            "room_id": str(room.id),
        },
    )
    assert new.status_code in (404, 409, 422)
    [entry] = await audit_rows(db)
    assert (entry.action, entry.reason, entry.detail) == (
        "room.deactivate",
        "Renovation",
        {"upcoming_bookings": 1},
    )

    again = await as_admin.post(f"/api/v1/admin/rooms/{room.id}/activate", json={})
    assert again.json()["is_active"] is True
    assert [e.action for e in await audit_rows(db)] == ["room.deactivate", "room.activate"]


async def test_deactivating_twice_writes_one_audit_row(
    as_admin: AsyncClient, make_room: RoomFactory, db: AsyncSession
) -> None:
    room = await make_room(name="Annex")
    for _ in range(2):
        assert (
            await as_admin.post(f"/api/v1/admin/rooms/{room.id}/deactivate", json={})
        ).status_code == 200
    assert len(await audit_rows(db)) == 1


async def test_the_hq_room_cannot_be_deactivated(as_admin: AsyncClient, db: AsyncSession) -> None:
    response = await as_admin.post(f"/api/v1/admin/rooms/{HQ_ROOM_ID}/deactivate", json={})
    assert response.status_code == 409
    assert await audit_rows(db) == []


async def test_a_booking_racing_a_deactivation_is_either_before_it_or_refused(
    as_admin: AsyncClient,
    make_client: ClientFactory,
    layla: Employee,
    make_room: RoomFactory,
    engine: AsyncEngine,
) -> None:
    """Deactivation locks the room row FOR UPDATE; booking reads it FOR SHARE and checks
    is_active, so no booking can be created in a room after its deactivation."""
    room = await make_room(name="Annex", capacity=6)
    as_layla = await make_client(EMPLOYEE_EMAIL)

    async def book(hour: int) -> int:
        response = await as_layla.post(
            "/api/v1/bookings",
            json={
                "title": "race",
                "start_at": iso(at(hour)),
                "end_at": iso(at(hour + 1)),
                "room_id": str(room.id),
            },
        )
        return response.status_code

    results = await asyncio.gather(
        book(9),
        as_admin.post(f"/api/v1/admin/rooms/{room.id}/deactivate", json={}),
        book(11),
    )
    async with engine.connect() as connection:
        deactivated_at = await connection.scalar(
            text(
                "SELECT created_at FROM admin_audit WHERE action = 'room.deactivate'"
                " AND target_id = :id"
            ),
            {"id": room.id},
        )
        made = (
            (
                await connection.execute(
                    text("SELECT created_at FROM bookings WHERE room_id = :id"), {"id": room.id}
                )
            )
            .scalars()
            .all()
        )
    assert results[1].status_code == 200
    assert all(created <= deactivated_at for created in made)
    assert sorted(code for code in (results[0], results[2])).count(201) == len(made)


# --- Bookings ------------------------------------------------------------------------------


async def test_an_admin_sees_every_employees_bookings_with_filters(
    as_admin: AsyncClient,
    layla: Employee,
    make_employee: EmployeeFactory,
    make_room: RoomFactory,
    make_booking: BookingFactory,
) -> None:
    omar = await make_employee(email="omar@example.com", full_name="Omar Test")
    annex = await make_room(name="Annex")
    first = await make_booking(layla, at(9), at(10), title="Layla planning")
    await make_booking(omar, at(11), at(12), title="Omar review", room_id=annex.id)
    await make_booking(omar, at(9, day=1), at(10, day=1), title="Gone", status="cancelled")

    everything = (await as_admin.get("/api/v1/admin/bookings")).json()
    assert everything["total"] == 3
    assert [b["title"] for b in everything["bookings"]] == ["Layla planning", "Omar review", "Gone"]
    row = everything["bookings"][0]
    assert (row["employee_name"], row["employee_email"], row["room_name"]) == (
        "Layla Test",
        EMPLOYEE_EMAIL,
        "Classroom",
    )
    assert row["id"] == str(first.id)
    assert "description" not in row

    async def titles(query: str) -> list[str]:
        page = (await as_admin.get(f"/api/v1/admin/bookings?{query}")).json()
        return [b["title"] for b in page["bookings"]]

    assert await titles(f"room_id={annex.id}") == ["Omar review"]
    assert await titles(f"employee_id={omar.id}") == ["Omar review", "Gone"]
    assert await titles("status=cancelled") == ["Gone"]
    assert await titles("search=omar%40example") == ["Omar review", "Gone"]
    assert await titles("search=PLANNING") == ["Layla planning"]
    assert await titles("search=%25") == []  # a literal %, not a wildcard
    day = base_day().isoformat()
    assert await titles(f"from={day}&to={day}") == ["Layla planning", "Omar review"]
    assert await titles("limit=1&offset=1") == ["Omar review"]


def enable_calendar_sync(use_settings: SettingsSetter, tmp_path: Path) -> None:
    """Sync configured (nothing here calls Google: listing only reads stored state)."""
    client_file = tmp_path / "client.json"
    client_file.write_text(json.dumps({"installed": {"client_id": "c", "client_secret": "s"}}))
    use_settings(
        google_calendar_id="test@group.calendar.google.com",
        google_oauth_client_file=client_file,
        google_oauth_refresh_token="test-refresh-token",
    )


async def set_sync_state(db: AsyncSession, booking: Booking, state: str) -> None:
    """The booking's calendar_sync row, as the sync engine would have left it."""
    await db.execute(
        text(
            "INSERT INTO calendar_sync (booking_id, desired, state) VALUES (:id, :desired, :state)"
        ),
        {
            "id": booking.id,
            "desired": "present" if booking.status == "confirmed" else "absent",
            "state": state,
        },
    )
    await db.commit()


async def test_the_calendar_sync_filter_is_applied_before_paging_and_counted(
    as_admin: AsyncClient,
    layla: Employee,
    make_employee: EmployeeFactory,
    make_booking: BookingFactory,
    db: AsyncSession,
    use_settings: SettingsSetter,
    tmp_path: Path,
) -> None:
    enable_calendar_sync(use_settings, tmp_path)
    omar = await make_employee(email="omar@example.com", full_name="Omar Test")
    states = {
        "Synced": "synced",
        "Pending one": "pending",
        "Failed one": "failed",
        "Failed two": "failed",
        "Pending two": "pending",
        "No record": None,
    }
    for hour, (title, state) in enumerate(states.items(), start=8):
        booking = await make_booking(
            omar if hour % 2 else layla, at(hour), at(hour + 1), title=title
        )
        if state is not None:
            await set_sync_state(db, booking, state)
    gone = await make_booking(
        layla, at(9, day=1), at(10, day=1), title="Failed gone", status="cancelled"
    )
    await set_sync_state(db, gone, "failed")

    async def page(query: str) -> dict:
        response = await as_admin.get(f"/api/v1/admin/bookings?{query}")
        assert response.status_code == 200, response.text
        return response.json()

    def titles(body: dict) -> list[str]:
        return [b["title"] for b in body["bookings"]]

    # Unfiltered: every booking, each with the state the filter matches on.
    everything = await page("")
    assert everything["total"] == 7
    assert {b["title"]: b["calendar_sync"] for b in everything["bookings"]} == {
        **states,
        "Failed gone": "failed",
    }

    # Only that state, soonest first as always, each booking once, and total counts them all.
    pending = await page("calendar_sync=pending")
    assert (titles(pending), pending["total"]) == (["Pending one", "Pending two"], 2)
    assert {b["calendar_sync"] for b in pending["bookings"]} == {"pending"}
    failed = await page("calendar_sync=failed")
    assert (titles(failed), failed["total"]) == (["Failed one", "Failed two", "Failed gone"], 3)
    assert {b["calendar_sync"] for b in failed["bookings"]} == {"failed"}
    assert len({b["id"] for b in failed["bookings"]}) == 3

    # Paging happens after the filter: total stays the filtered count on every page.
    first = await page("calendar_sync=failed&limit=2&offset=0")
    second = await page("calendar_sync=failed&limit=2&offset=2")
    assert (titles(first), first["total"]) == (["Failed one", "Failed two"], 3)
    assert (titles(second), second["total"]) == (["Failed gone"], 3)
    beyond = await page("calendar_sync=failed&limit=2&offset=4")
    assert (titles(beyond), beyond["total"]) == ([], 3)

    # Together with the existing filters.
    assert titles(await page("calendar_sync=failed&status=cancelled")) == ["Failed gone"]
    assert titles(await page("calendar_sync=failed&status=confirmed")) == [
        "Failed one",
        "Failed two",
    ]
    assert titles(await page("calendar_sync=failed&search=two")) == ["Failed two"]
    assert titles(await page(f"calendar_sync=pending&employee_id={omar.id}")) == ["Pending one"]
    day = base_day().isoformat()
    by_day = await page(f"calendar_sync=failed&from={day}&to={day}")
    assert (titles(by_day), by_day["total"]) == (["Failed one", "Failed two"], 2)


@pytest.mark.parametrize("value", ["synced", "disabled", "FAILED", "", "failed,pending"])
async def test_an_unsupported_calendar_sync_filter_is_refused(
    as_admin: AsyncClient, value: str
) -> None:
    response = await as_admin.get("/api/v1/admin/bookings", params={"calendar_sync": value})
    assert response.status_code == 422


async def test_while_sync_is_off_the_calendar_sync_filter_matches_nothing(
    as_admin: AsyncClient, layla: Employee, make_booking: BookingFactory, db: AsyncSession
) -> None:
    # A row left from when sync was on: the answer shows "disabled", never its old state.
    booking = await make_booking(layla, at(9), at(10), title="Old failure")
    await set_sync_state(db, booking, "failed")

    shown = (await as_admin.get("/api/v1/admin/bookings")).json()
    assert [b["calendar_sync"] for b in shown["bookings"]] == ["disabled"]
    for state in ("failed", "pending"):
        filtered = (await as_admin.get(f"/api/v1/admin/bookings?calendar_sync={state}")).json()
        assert filtered == {"bookings": [], "total": 0}


async def test_the_calendar_sync_filter_is_for_administrators_only(
    client: AsyncClient, as_layla: AsyncClient
) -> None:
    assert (await client.get("/api/v1/admin/bookings?calendar_sync=failed")).status_code == 401
    assert (await as_layla.get("/api/v1/admin/bookings?calendar_sync=failed")).status_code == 403


async def test_an_admin_cancels_on_behalf_and_the_booker_sees_the_reason(
    as_admin: AsyncClient,
    as_layla: AsyncClient,
    admin_user: Employee,
    layla: Employee,
    make_booking: BookingFactory,
    db: AsyncSession,
) -> None:
    booking = await make_booking(layla, at(9), at(10))

    response = await as_admin.post(
        f"/api/v1/admin/bookings/{booking.id}/cancel", json={"reason": "  Fire drill  "}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": str(booking.id),
        "status": "cancelled",
        "cancel_reason": "Fire drill",
        "calendar_sync": "disabled",
    }
    stored = await db.scalar(
        select(Booking).where(Booking.id == booking.id).execution_options(populate_existing=True)
    )
    assert stored is not None
    assert (stored.status, stored.cancelled_by, stored.cancel_reason) == (
        "cancelled",
        admin_user.id,
        "Fire drill",
    )
    [entry] = await audit_rows(db)
    assert (entry.action, entry.target_id, entry.reason) == (
        "booking.cancel",
        booking.id,
        "Fire drill",
    )
    assert entry.detail["employee_id"] == str(layla.id)
    seen = (await as_layla.get(f"/api/v1/bookings/{booking.id}")).json()
    assert (seen["status"], seen["cancelled_by_office"], seen["cancel_reason"]) == (
        "cancelled",
        True,
        "Fire drill",
    )
    page = (await as_admin.get("/api/v1/admin/bookings")).json()
    assert page["bookings"][0]["cancelled_by_name"] == "Office Admin"


async def test_an_employees_own_cancellation_shows_no_office_reason(
    as_layla: AsyncClient, layla: Employee, make_booking: BookingFactory
) -> None:
    booking = await make_booking(layla, at(9), at(10))
    cancelled = (await as_layla.delete(f"/api/v1/bookings/{booking.id}")).json()
    assert (cancelled["cancelled_by_office"], cancelled["cancel_reason"]) == (False, None)


@pytest.mark.parametrize("reason", ["", "  ", "ab", "x" * 301, "nul\x00here"])
async def test_a_cancellation_needs_a_real_reason(
    as_admin: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    db: AsyncSession,
    reason: str,
) -> None:
    booking = await make_booking(layla, at(9), at(10))
    response = await as_admin.post(
        f"/api/v1/admin/bookings/{booking.id}/cancel", json={"reason": reason}
    )
    assert response.status_code == 422
    assert await db.scalar(text("SELECT status FROM bookings")) == "confirmed"
    assert await audit_rows(db) == []


async def test_cancelled_ended_and_unknown_bookings_are_refused(
    as_admin: AsyncClient, layla: Employee, make_booking: BookingFactory, db: AsyncSession
) -> None:
    cancelled = await make_booking(layla, at(9), at(10), status="cancelled")
    now = datetime.now(UTC)
    ended = await make_booking(layla, now - timedelta(hours=3), now - timedelta(hours=2))

    for booking_id, status in ((cancelled.id, 409), (ended.id, 409), (uuid.uuid4(), 404)):
        response = await as_admin.post(
            f"/api/v1/admin/bookings/{booking_id}/cancel", json={"reason": "Not needed"}
        )
        assert response.status_code == status
    assert await audit_rows(db) == []


async def test_a_booker_and_an_admin_cancelling_at_once_record_one_cancellation(
    as_admin: AsyncClient,
    as_layla: AsyncClient,
    layla: Employee,
    make_booking: BookingFactory,
    db: AsyncSession,
) -> None:
    booking = await make_booking(layla, at(9), at(10))

    own, office = await asyncio.gather(
        as_layla.delete(f"/api/v1/bookings/{booking.id}"),
        as_admin.post(f"/api/v1/admin/bookings/{booking.id}/cancel", json={"reason": "Clash"}),
    )

    assert own.status_code == 200
    assert office.status_code in (200, 409)
    audits = await audit_rows(db)
    by_office = await db.scalar(
        text("SELECT cancelled_by IS NOT NULL FROM bookings WHERE id = :id"), {"id": booking.id}
    )
    assert len(audits) == (1 if office.status_code == 200 else 0) == int(by_office)


async def test_the_database_refuses_inconsistent_admin_cancellations(
    db: AsyncSession, layla: Employee, admin_user: Employee, make_booking: BookingFactory
) -> None:
    booking = await make_booking(layla, at(9), at(10))
    ids = {"admin": admin_user.id, "id": booking.id}  # read now: a rollback expires them
    bad = [
        "UPDATE bookings SET cancelled_by = :admin, cancel_reason = 'Fire drill'",  # confirmed
        "UPDATE bookings SET status = 'cancelled', cancelled_by = :admin",  # no reason
        "UPDATE bookings SET status = 'cancelled', cancel_reason = 'Fire drill'",  # no admin
        "UPDATE bookings SET status = 'cancelled', cancelled_by = :admin, cancel_reason = ' x '",
    ]
    for sql in bad:
        with pytest.raises(DBAPIError, match="ck_bookings_admin_cancellation_valid"):
            await db.execute(text(sql + " WHERE id = :id"), ids)
        await db.rollback()


# --- Audit trail ------------------------------------------------------------------------------


async def test_the_audit_trail_lists_newest_first_and_filters_by_target(
    as_admin: AsyncClient, make_room: RoomFactory
) -> None:
    room = await make_room(name="Annex")
    await as_admin.patch(f"/api/v1/admin/rooms/{room.id}", json={"capacity": 9})
    await as_admin.post(f"/api/v1/admin/rooms/{room.id}/deactivate", json={"reason": "Leak"})

    entries = (await as_admin.get("/api/v1/admin/audit")).json()
    assert [e["action"] for e in entries] == ["room.deactivate", "room.update"]
    assert entries[0]["actor_name"] == "Office Admin"
    assert entries[0]["reason"] == "Leak"
    only = (
        await as_admin.get(f"/api/v1/admin/audit?target_type=room&target_id={room.id}&limit=1")
    ).json()
    assert [e["action"] for e in only] == ["room.deactivate"]


async def test_the_audit_trail_is_append_only(
    as_admin: AsyncClient, make_room: RoomFactory, engine: AsyncEngine
) -> None:
    room = await make_room(name="Annex")
    await as_admin.patch(f"/api/v1/admin/rooms/{room.id}", json={"capacity": 9})
    for sql in ("UPDATE admin_audit SET reason = 'edited'", "DELETE FROM admin_audit"):
        async with engine.connect() as connection:
            with pytest.raises(DBAPIError, match="admin_audit is append-only"):
                await connection.execute(text(sql))
            await connection.rollback()
    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT count(*) FROM admin_audit")) == 1


async def test_a_failed_change_writes_no_audit_and_a_failed_audit_undoes_the_change(
    as_admin: AsyncClient,
    make_room: RoomFactory,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The change and its audit row are one transaction."""
    from app import admin as admin_module

    room = await make_room(name="Annex", capacity=6)
    original = admin_module.audit

    def broken_audit(db: AsyncSession, **kwargs: object) -> AdminAudit:
        kwargs["action"] = "room.explode"  # refused by ck_admin_audit_action_valid
        entry = AdminAudit(detail={}, **{k: v for k, v in kwargs.items() if k != "detail"})
        db.add(entry)
        return entry

    monkeypatch.setattr(admin_module, "audit", broken_audit)
    with pytest.raises(DBAPIError):
        await as_admin.patch(f"/api/v1/admin/rooms/{room.id}", json={"capacity": 9})
    monkeypatch.setattr(admin_module, "audit", original)
    assert await db.scalar(text("SELECT capacity FROM rooms WHERE id = :id"), {"id": room.id}) == 6


# --- Utilisation and policies ----------------------------------------------------------------


async def test_utilisation_counts_confirmed_minutes_within_open_hours(
    as_admin: AsyncClient,
    layla: Employee,
    make_room: RoomFactory,
    make_booking: BookingFactory,
    use_settings,  # noqa: ANN001
) -> None:
    use_settings(office_open="08:00", office_close="18:00", working_days=None)
    annex = await make_room(name="Annex", capacity=10)
    await make_booking(layla, at(9), at(11), room_id=annex.id, attendee_count=4)
    await make_booking(layla, at(7), at(9), room_id=annex.id, attendee_count=6)  # 1h counts
    await make_booking(layla, at(13), at(14), room_id=annex.id, status="cancelled")
    day = base_day().isoformat()

    rows = (await as_admin.get(f"/api/v1/admin/utilisation?from={day}&to={day}")).json()

    by_name = {row["room_name"]: row for row in rows}
    assert by_name["Annex"]["open_minutes"] == 600
    assert by_name["Annex"]["booked_minutes"] == 180
    assert by_name["Annex"]["bookings"] == 2
    assert by_name["Annex"]["utilisation"] == 0.3
    assert by_name["Annex"]["average_attendees"] == 5.0
    assert by_name["Classroom"]["booked_minutes"] == 0


@pytest.mark.parametrize(
    "query", ["from=2026-12-10&to=2026-12-01", "from=2026-01-01&to=2026-12-31", "from=2026-12-01"]
)
async def test_utilisation_refuses_bad_periods(as_admin: AsyncClient, query: str) -> None:
    assert (await as_admin.get(f"/api/v1/admin/utilisation?{query}")).status_code == 422


async def test_policies_are_shown_read_only(as_admin: AsyncClient, use_settings) -> None:  # noqa: ANN001
    use_settings(office_open="08:00", office_close="17:00", working_days="sun,mon,tue,wed,thu")
    policies = (await as_admin.get("/api/v1/admin/policies")).json()
    assert policies["office_open"] == "08:00"
    assert policies["working_days"] == ["mon", "tue", "wed", "thu", "sun"]
    assert (await as_admin.put("/api/v1/admin/policies", json={})).status_code == 405


async def test_no_request_body_anywhere_can_set_a_role() -> None:
    """The request models refuse a role (tested end to end in test_registration.py);
    here: no route's request body has a field that could set one."""
    schemas = app.openapi()["components"]["schemas"]
    for name, schema in schemas.items():
        fields = set(schema.get("properties", {}))
        if name.endswith(("Out", "Read", "Page")) or name in (
            "HTTPValidationError",
            "ValidationError",
        ):
            continue
        assert not fields & {"role", "is_admin", "admin"}, name


async def test_room_list_for_employees_is_unchanged(
    as_layla: AsyncClient, make_room: RoomFactory
) -> None:
    await make_room(name="Hidden", is_active=False)
    names = [room["name"] for room in (await as_layla.get("/api/v1/rooms")).json()]
    assert names == ["Classroom"]
