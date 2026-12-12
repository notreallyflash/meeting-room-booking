"""The pilot's first journey, end to end: register, verify, sign in, book, sign out.

One fictitious employee on the test database; email goes to a recorder, never out.
Each step is covered in detail elsewhere (test_registration.py, test_auth.py,
test_bookings_api.py); this test proves they work together, in order.
"""

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.rooms import HQ_ROOM_ID
from tests.conftest import at, iso
from tests.test_registration import (  # noqa: F401 (fixtures)
    COMPLETE,
    LOGIN,
    ME,
    REGISTER,
    RecordingMailer,
    enabled,
    mailer,
    stored,
)

LOGOUT = "/api/v1/auth/logout"
EMAIL = "pilot.tester@example.test"  # fictitious
PASSWORD = "pilot-journey-passphrase"  # fictitious, test only


async def test_a_new_employee_registers_signs_in_books_and_signs_out(
    client: AsyncClient,
    enabled: object,  # noqa: F811
    mailer: RecordingMailer,  # noqa: F811
    db: AsyncSession,
) -> None:
    # 1. Register: the same answer as for any address, and a link by email.
    asked = await client.post(REGISTER, json={"full_name": "Pilot Tester", "email": EMAIL})
    assert asked.status_code == 202
    assert [sent.to for sent in mailer.sent] == [EMAIL]
    assert await stored(db, EMAIL) is None  # nothing exists until the link is used

    # 2. A role or admin flag in the request is refused, not ignored.
    smuggled = await client.post(
        REGISTER, json={"full_name": "Pilot Tester", "email": EMAIL, "is_admin": True}
    )
    assert smuggled.status_code == 422

    # 3. Finish with a password: an ordinary, active employee with an Argon2id hash.
    done = await client.post(COMPLETE, json={"token": mailer.link_token(0), "password": PASSWORD})
    assert done.status_code == 201
    employee = await stored(db, EMAIL)
    assert employee is not None and employee.is_active
    assert employee.password_hash.startswith("$argon2id$")
    assert PASSWORD not in employee.password_hash
    assert "mrb_session" not in done.cookies  # not signed in automatically

    # 4. Sign in at once; the session is a server-side one, held in a cookie.
    login = await client.post(LOGIN, json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 200
    cookie = client.cookies.get("mrb_session")
    assert cookie

    # 5. "Reload": a new connection with the same cookie is still signed in.
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test", cookies={"mrb_session": cookie}
    ) as reloaded:
        assert (await reloaded.get(ME)).json()["email"] == EMAIL

    # 6. Book a room, and see it in My bookings.
    booked = await client.post(
        "/api/v1/bookings",
        json={
            "title": "Pilot check-in",
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
            "room_id": str(HQ_ROOM_ID),
        },
    )
    assert booked.status_code == 201, booked.text
    booking_id = booked.json()["id"]
    mine = (await client.get("/api/v1/bookings/mine")).json()
    assert [b["id"] for b in mine] == [booking_id]

    # 7. Sign out: the cookie, even a copy taken before, no longer works.
    assert (await client.post(LOGOUT)).status_code == 204
    assert (await client.get(ME)).status_code == 401
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test", cookies={"mrb_session": cookie}
    ) as stale:
        assert (await stale.get(ME)).status_code == 401

    # 8. Sign in again and cancel the booking.
    assert (
        await client.post(LOGIN, json={"email": EMAIL, "password": PASSWORD})
    ).status_code == 200
    cancelled = await client.delete(f"/api/v1/bookings/{booking_id}")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
