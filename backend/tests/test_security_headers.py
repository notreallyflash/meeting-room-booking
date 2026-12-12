"""Security headers on every API response (MRB-SEC-10, I-10)."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient, Response
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from app.config import get_settings
from app.main import app
from app.security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware
from tests.conftest import ClientFactory, EmployeeFactory, at

EXPECTED = {
    "x-content-type-options": "nosniff",
    "cache-control": "no-store",
    "content-security-policy": "frame-ancestors 'none'",
}
FOREIGN = "https://evil.example"


def assert_security_headers(response: Response) -> None:
    for name, value in EXPECTED.items():
        assert response.headers.get_list(name) == [value], name  # present exactly once
    assert "strict-transport-security" not in response.headers  # belongs on the proxy


@pytest.fixture
async def signed_in(make_client: ClientFactory, make_employee: EmployeeFactory) -> AsyncClient:
    employee = await make_employee()
    return await make_client(logged_in_as=employee.email)


# --- Normal responses ---------------------------------------------------------------------------


async def test_normal_api_responses_carry_the_headers(signed_in: AsyncClient) -> None:
    responses = [
        await signed_in.get("/api/v1/health"),
        await signed_in.get("/api/v1/auth/me"),
        await signed_in.get("/api/v1/availability", params={"date": at(10).date().isoformat()}),
        await signed_in.post(
            "/api/v1/bookings",
            json={"title": "Sync", "start_at": at(10).isoformat(), "end_at": at(11).isoformat()},
        ),
        await signed_in.get("/api/v1/bookings/mine"),
        await signed_in.get("/api/v1/rooms"),
    ]

    assert [r.status_code for r in responses] == [200, 200, 200, 201, 200, 200]
    for response in responses:
        assert_security_headers(response)


async def test_login_and_logout_responses_carry_the_headers(
    make_client: ClientFactory, make_employee: EmployeeFactory
) -> None:
    employee = await make_employee()
    client = await make_client()

    login = await client.post(
        "/api/v1/auth/login", json={"email": employee.email, "password": "wrong-password-123"}
    )
    logout = await client.post("/api/v1/auth/logout")

    assert (login.status_code, logout.status_code) == (401, 204)
    assert_security_headers(login)
    assert_security_headers(logout)


# --- Error responses ----------------------------------------------------------------------------


async def test_error_responses_carry_the_headers(
    make_client: ClientFactory, signed_in: AsyncClient
) -> None:
    anonymous = await make_client()
    limit = get_settings().max_request_body_bytes  # the running app's limit

    unauthenticated = await anonymous.get("/api/v1/auth/me")
    foreign_origin = await signed_in.post("/api/v1/auth/logout", headers={"Origin": FOREIGN})
    missing_booking = await signed_in.get(f"/api/v1/bookings/{uuid.uuid4()}")
    unknown_route = await anonymous.get("/api/v1/no-such-route")
    too_large = await anonymous.post(
        "/api/v1/auth/login",
        content=b"x" * (limit + 1),
        headers={"Content-Type": "application/json"},
    )
    invalid = await anonymous.post("/api/v1/auth/login", json={"email": "x"})

    statuses = [
        unauthenticated.status_code,
        foreign_origin.status_code,  # from the Origin-check middleware
        missing_booking.status_code,
        unknown_route.status_code,
        too_large.status_code,  # from the body-limit middleware
        invalid.status_code,  # from FastAPI's request validation
    ]
    assert statuses == [401, 403, 404, 404, 413, 422]
    for response in (
        unauthenticated,
        foreign_origin,
        missing_booking,
        unknown_route,
        too_large,
        invalid,
    ):
        assert_security_headers(response)


async def test_cors_preflight_replies_carry_the_headers(make_client: ClientFactory) -> None:
    origins = get_settings().cors_origins
    if not origins:
        pytest.skip("CORS_ORIGINS is empty in this environment")
    client = await make_client()

    preflight = await client.options(
        "/api/v1/bookings",
        headers={"Origin": origins[0], "Access-Control-Request-Method": "POST"},
    )

    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origins[0]  # CORS unchanged
    assert_security_headers(preflight)


# --- Documentation ------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_documentation_responses_carry_the_headers(
    make_client: ClientFactory, path: str
) -> None:
    client = await make_client()

    response = await client.get(path)

    assert response.status_code == 200
    assert_security_headers(response)


# --- Placement and behaviour of the middleware --------------------------------------------------


def test_it_is_the_outermost_middleware() -> None:
    order = [middleware.cls for middleware in app.user_middleware]  # outermost first

    assert order[0] is SecurityHeadersMiddleware


def test_the_headers_are_exactly_the_three_agreed_ones() -> None:
    assert {name.lower(): value for name, value in SECURITY_HEADERS.items()} == EXPECTED


async def test_a_header_the_response_already_set_is_kept() -> None:
    async def endpoint(_request: Request) -> JSONResponse:
        return JSONResponse({}, headers={"Cache-Control": "public, max-age=60"})

    wrapped = SecurityHeadersMiddleware(Starlette(routes=[Route("/", endpoint)]))
    async with AsyncClient(transport=ASGITransport(app=wrapped), base_url="https://t") as c:
        response = await c.get("/")

    assert response.headers.get_list("cache-control") == ["public, max-age=60"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'"
