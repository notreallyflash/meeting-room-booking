"""Server-side Origin check (CSRF protection) for state-changing requests (MRB-SEC-09)."""

import pytest
from fastapi.middleware.cors import CORSMiddleware
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Message, Receive, Scope, Send

from app.auth.sessions import COOKIE_NAME
from app.body_limit import RequestBodyLimitMiddleware
from app.config import get_settings
from app.main import app
from app.models import AuthSession, Booking
from app.origin_check import FORBIDDEN_ORIGIN, OriginCheckMiddleware
from app.security_headers import SecurityHeadersMiddleware
from tests.conftest import TEST_PASSWORD, ClientFactory, EmployeeFactory, at, iso

LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"
BOOKINGS = "/api/v1/bookings"

EMAIL = "layla@example.com"
CREDENTIALS = {"email": EMAIL, "password": TEST_PASSWORD}
FOREIGN = "https://evil.example"
REFUSED = {"detail": FORBIDDEN_ORIGIN}
ALLOWED = "https://rooms.example.com"


def booking() -> dict[str, str]:
    return {"title": "Team sync", "start_at": iso(at(10)), "end_at": iso(at(11))}


def assert_refused_without_cors(response: Response) -> None:
    assert response.status_code == 403
    assert response.json() == REFUSED
    assert "set-cookie" not in response.headers
    # Nothing that would let the foreign page read the response, or anything else.
    assert not [name for name in response.headers if name.startswith("access-control-")]


# --- The middleware on its own ---------------------------------------------------------------


class Recorder:
    """A tiny app behind the middleware that records whether it ran or read the body."""

    def __init__(self) -> None:
        self.handled = 0
        self.body_reads = 0

    def app(self) -> OriginCheckMiddleware:
        async def endpoint(request: Request) -> JSONResponse:
            self.handled += 1
            await request.body()
            return JSONResponse({"ok": True})

        methods = ["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"]
        inner = Starlette(routes=[Route("/", endpoint, methods=methods)])

        async def counting(scope: Scope, receive: Receive, send: Send) -> None:
            async def counted_receive() -> Message:
                self.body_reads += 1
                return await receive()

            await inner(scope, counted_receive, send)

        return OriginCheckMiddleware(counting, allowed_origins=[ALLOWED])


async def call(method: str, headers: list[tuple[str, str]] | None = None) -> tuple[int, Recorder]:
    recorder = Recorder()
    async with AsyncClient(transport=ASGITransport(app=recorder.app()), base_url="https://t") as c:
        response = await c.request(method, "/", headers=headers or [], content=b'{"x": 1}')
    return response.status_code, recorder


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize(
    "origin",
    [FOREIGN, "null", "https://rooms.example.com.evil.example", "HTTPS://ROOMS.EXAMPLE.COM"],
)
async def test_unsafe_methods_from_other_origins_never_reach_the_handler(
    method: str, origin: str
) -> None:
    status, recorder = await call(method, [("Origin", origin)])

    assert status == 403
    assert recorder.handled == 0
    assert recorder.body_reads == 0  # refused before the body is even read


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_unsafe_methods_from_an_allowed_or_absent_origin_go_through(method: str) -> None:
    for headers in ([("Origin", ALLOWED)], []):
        status, recorder = await call(method, headers)

        assert status == 200
        assert recorder.handled == 1


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
async def test_safe_methods_are_never_blocked(method: str) -> None:
    status, recorder = await call(method, [("Origin", FOREIGN)])

    assert status == 200
    assert recorder.handled == 1


async def test_a_second_foreign_origin_header_is_not_ignored() -> None:
    for headers in (
        [("Origin", ALLOWED), ("Origin", FOREIGN)],
        [("Origin", FOREIGN), ("Origin", ALLOWED)],
    ):
        status, recorder = await call("POST", headers)

        assert status == 403
        assert recorder.handled == 0


async def test_with_no_configured_origins_only_requests_without_one_go_through() -> None:
    recorder = Recorder()
    guarded = OriginCheckMiddleware(recorder.app().app, allowed_origins=[])
    async with AsyncClient(transport=ASGITransport(app=guarded), base_url="https://t") as c:
        with_origin = await c.post("/", headers={"Origin": ALLOWED})
        without = await c.post("/")

    assert (with_origin.status_code, without.status_code) == (403, 200)
    assert recorder.handled == 1


# --- How it sits in the real application -----------------------------------------------------


def test_it_sits_outside_cors_and_uses_the_cors_origins() -> None:
    order = [middleware.cls for middleware in app.user_middleware]  # outermost first

    # Security headers, then the Origin check, then CORS, then the body limit: a
    # refused request never reaches CORS (so it gets no CORS headers) and its body
    # is never read, while still getting the security headers (MRB-SEC-10).
    assert order.index(SecurityHeadersMiddleware) == 0
    assert order.index(OriginCheckMiddleware) == 1
    assert order.index(OriginCheckMiddleware) < order.index(CORSMiddleware)
    assert order.index(CORSMiddleware) < order.index(RequestBodyLimitMiddleware)

    configured = get_settings().cors_origins
    origin_check = app.user_middleware[order.index(OriginCheckMiddleware)]
    cors = app.user_middleware[order.index(CORSMiddleware)]
    assert list(origin_check.kwargs["allowed_origins"]) == configured
    assert list(cors.kwargs["allow_origins"]) == configured


def allowed_origin() -> str:
    """An origin the running app allows (the app's middleware is built from .env at import)."""
    origins = get_settings().cors_origins
    if not origins:
        pytest.skip("CORS_ORIGINS is empty in this environment")
    return origins[0]


async def counts(db: AsyncSession) -> tuple[int, int, int]:
    return (
        await db.scalar(select(func.count()).select_from(Booking)),
        await db.scalar(select(func.count()).select_from(AuthSession)),
        await db.scalar(text("SELECT count(*) FROM login_throttles")),
    )


async def test_a_foreign_origin_cannot_create_a_booking(
    make_client: ClientFactory, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    signed_in = await make_client(logged_in_as=EMAIL)
    before = await counts(db)

    response = await signed_in.post(BOOKINGS, json=booking(), headers={"Origin": FOREIGN})

    assert_refused_without_cors(response)
    assert await counts(db) == before
    assert before[0] == 0


async def test_refusal_comes_before_parsing_and_authentication(
    make_client: ClientFactory,
) -> None:
    anonymous = await make_client()

    # Not signed in and not even JSON: a handler would answer 401 or 422.
    response = await anonymous.post(
        BOOKINGS, content=b"not json", headers={"Origin": FOREIGN, "Content-Type": "text/plain"}
    )

    assert_refused_without_cors(response)


async def test_a_foreign_origin_cannot_log_in(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()

    response = await client.post(LOGIN, json=CREDENTIALS, headers={"Origin": FOREIGN})

    assert_refused_without_cors(response)
    # The handler never ran: no session, and not even a throttle attempt was recorded.
    assert await counts(db) == (0, 0, 0)
    assert COOKIE_NAME not in client.cookies


async def test_a_foreign_origin_cannot_log_the_employee_out(
    make_client: ClientFactory, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    signed_in = await make_client(logged_in_as=EMAIL)
    before = await counts(db)

    response = await signed_in.post(LOGOUT, headers={"Origin": FOREIGN})

    assert_refused_without_cors(response)
    assert await counts(db) == before  # the session row is still there
    assert (await signed_in.get(ME)).status_code == 200  # and still works


@pytest.mark.parametrize("path", [LOGIN, LOGOUT, BOOKINGS])
async def test_origin_null_is_refused(
    make_client: ClientFactory, make_employee: EmployeeFactory, db: AsyncSession, path: str
) -> None:
    await make_employee()
    signed_in = await make_client(logged_in_as=EMAIL)
    before = await counts(db)
    body = CREDENTIALS if path == LOGIN else booking() if path == BOOKINGS else None

    response = await signed_in.post(path, json=body, headers={"Origin": "null"})

    assert_refused_without_cors(response)
    assert await counts(db) == before


async def test_a_foreign_origin_cannot_cancel_a_booking(
    make_client: ClientFactory, make_employee: EmployeeFactory
) -> None:
    await make_employee()
    signed_in = await make_client(logged_in_as=EMAIL)
    booking_id = (await signed_in.post(BOOKINGS, json=booking())).json()["id"]

    response = await signed_in.delete(f"{BOOKINGS}/{booking_id}", headers={"Origin": FOREIGN})

    assert_refused_without_cors(response)
    assert (await signed_in.get(f"{BOOKINGS}/{booking_id}")).json()["status"] == "confirmed"


async def test_an_allowed_origin_can_log_in_book_and_log_out(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    origin = allowed_origin()
    await make_employee()
    headers = {"Origin": origin}

    login = await client.post(LOGIN, json=CREDENTIALS, headers=headers)
    created = await client.post(BOOKINGS, json=booking(), headers=headers)
    logout = await client.post(LOGOUT, headers=headers)

    assert login.status_code == 200
    assert created.status_code == 201
    assert logout.status_code == 204
    for response in (login, created, logout):  # CORS still answers the allowed origin
        assert response.headers["access-control-allow-origin"] == origin
        assert response.headers["access-control-allow-credentials"] == "true"
    assert (await client.get(ME)).status_code == 401


async def test_requests_without_an_origin_still_work(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()

    assert (await client.post(LOGIN, json=CREDENTIALS)).status_code == 200
    assert (await client.post(BOOKINGS, json=booking())).status_code == 201
    assert (await client.post(LOGOUT)).status_code == 204


async def test_reads_from_a_foreign_origin_are_unaffected_and_get_no_cors_permission(
    make_client: ClientFactory, make_employee: EmployeeFactory
) -> None:
    await make_employee()
    signed_in = await make_client(logged_in_as=EMAIL)
    headers = {"Origin": FOREIGN}

    me = await signed_in.get(ME, headers=headers)
    day = await signed_in.get(
        "/api/v1/availability", params={"date": at(10).date().isoformat()}, headers=headers
    )

    assert me.status_code == 200
    assert day.status_code == 200
    for response in (me, day):  # served, but a foreign page still cannot read it
        assert "access-control-allow-origin" not in response.headers


async def test_cors_preflights_are_unchanged(client: AsyncClient) -> None:
    origin = allowed_origin()
    ask = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }

    allowed = await client.options(BOOKINGS, headers={"Origin": origin, **ask})
    foreign = await client.options(BOOKINGS, headers={"Origin": FOREIGN, **ask})

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == origin
    assert foreign.status_code == 400  # Starlette refuses the preflight, as before
    assert "access-control-allow-origin" not in foreign.headers
