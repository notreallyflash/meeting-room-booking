"""Request body size limit (app/body_limit.py)."""

import hashlib
import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.body_limit import BAD_LENGTH, TOO_LARGE, RequestBodyLimitMiddleware
from app.config import get_settings
from app.main import app
from app.models import LoginThrottle
from tests.conftest import TEST_PASSWORD, ClientFactory, EmployeeFactory, at, iso

LIMIT = 100


async def echo(scope: Scope, receive: Receive, send: Send) -> None:
    """Reads the whole body (outside FastAPI) and reports what arrived."""
    body = await Request(scope, receive).body()
    response = JSONResponse({"length": len(body), "sha256": hashlib.sha256(body).hexdigest()})
    await response(scope, receive, send)


@dataclass
class Result:
    status: int
    json: object
    chunks_read: int
    content_type: str


async def call(
    asgi_app: object,
    chunks: Sequence[bytes],
    headers: Sequence[tuple[str, str]] = (),
    method: str = "POST",
) -> Result:
    """Drive an ASGI app with exactly these body chunks and headers."""
    messages = [
        {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        for index, chunk in enumerate(chunks)
    ] or [{"type": "http.request", "body": b"", "more_body": False}]
    pulled = 0

    async def receive() -> dict:
        nonlocal pulled
        if pulled < len(messages):
            pulled += 1
            return messages[pulled - 1]
        return {"type": "http.disconnect"}

    sent: list[dict] = []

    async def send(message: dict) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": "/echo",
        "raw_path": b"/echo",
        "root_path": "",
        "query_string": b"",
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers]
        + [(b"content-type", b"application/json")],
        "client": ("203.0.113.1", 1234),
        "server": ("test", 80),
    }
    await asgi_app(scope, receive, send)

    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    response_headers = dict(start["headers"])
    return Result(
        status=start["status"],
        json=json.loads(body),
        chunks_read=pulled,
        content_type=response_headers.get(b"content-type", b"").decode(),
    )


limited = RequestBodyLimitMiddleware(echo, max_bytes=LIMIT)


def length(body: bytes) -> tuple[str, str]:
    return ("content-length", str(len(body)))


def echoed(body: bytes) -> dict[str, object]:
    return {"length": len(body), "sha256": hashlib.sha256(body).hexdigest()}


# --- Size boundaries ------------------------------------------------------------------


async def test_a_body_below_the_limit_reaches_the_handler_intact() -> None:
    body = b"x" * 60

    result = await call(limited, [body], [length(body)])

    assert result.status == 200
    assert result.json == echoed(body)


async def test_a_body_exactly_at_the_limit_is_accepted() -> None:
    body = b"y" * LIMIT

    result = await call(limited, [body], [length(body)])

    assert result.status == 200
    assert result.json == echoed(body)


async def test_one_byte_over_the_limit_is_refused() -> None:
    body = b"z" * (LIMIT + 1)

    with_length = await call(limited, [body], [length(body)])
    without_length = await call(limited, [body])

    assert with_length.status == without_length.status == 413
    assert with_length.json == without_length.json == {"detail": TOO_LARGE}
    assert with_length.chunks_read == 0  # refused from the header, body never read


async def test_an_oversized_declared_length_is_refused_before_reading_the_body() -> None:
    result = await call(limited, [b"{}"], [("content-length", "10000000000")])

    assert result.status == 413
    assert result.json == {"detail": TOO_LARGE}
    assert result.chunks_read == 0


# --- Bodies without a usable Content-Length ------------------------------------------------


async def test_a_body_without_content_length_under_the_limit_is_accepted() -> None:
    chunks = [b"a" * 40, b"b" * 40]

    result = await call(limited, chunks)

    assert result.status == 200
    assert result.json == echoed(b"".join(chunks))  # chunks arrive intact and in order


async def test_a_chunked_body_over_the_limit_is_stopped_as_it_arrives() -> None:
    chunks = [b"c" * 40] * 10  # 400 bytes in all, no Content-Length

    result = await call(limited, chunks)

    assert result.status == 413
    assert result.json == {"detail": TOO_LARGE}
    assert result.chunks_read == 3  # stopped at the chunk that passed 100 bytes, not all 10


async def test_a_content_length_that_understates_the_body_does_not_bypass_the_limit() -> None:
    chunks = [b"d" * 60, b"d" * 60]  # 120 bytes sent ...

    result = await call(limited, chunks, [("content-length", "10")])  # ... "10" declared

    assert result.status == 413
    assert result.json == {"detail": TOO_LARGE}


@pytest.mark.parametrize(
    "headers",
    [
        [("content-length", "abc")],
        [("content-length", "-1")],
        [("content-length", "")],
        [("content-length", "1e2")],
        [("content-length", "+10")],
        [("content-length", "١٠")],  # non-ASCII digits
        [("content-length", "10, 20")],
        [("content-length", "10"), ("content-length", "20")],
    ],
    ids=[
        "letters",
        "negative",
        "empty",
        "exponent",
        "plus-sign",
        "non-ascii-digits",
        "conflicting-list",
        "conflicting-repeated",
    ],
)
async def test_a_malformed_content_length_is_refused(headers: list[tuple[str, str]]) -> None:
    result = await call(limited, [b"x" * 10], headers)

    assert result.status == 400
    assert result.json == {"detail": BAD_LENGTH}
    assert result.chunks_read == 0


@pytest.mark.parametrize("digits", [19, 5000, 100_000], ids=["19-digits", "5000", "100000"])
async def test_an_extremely_long_content_length_is_413_not_a_crash(digits: int) -> None:
    """Python refuses to int() digit strings over 4300 digits; that must not become a 500."""
    result = await call(limited, [b"{}"], [("content-length", "9" * digits)])

    assert result.status == 413
    assert result.json == {"detail": TOO_LARGE}
    assert result.chunks_read == 0


async def test_leading_zeros_do_not_change_the_declared_length() -> None:
    body = b"f" * 10

    padded = await call(limited, [body], [("content-length", "0" * 5000 + "10")])
    oversized = await call(limited, [b"{}"], [("content-length", "0" * 5000 + "101")])

    assert padded.status == 200
    assert padded.json == echoed(body)
    assert oversized.status == 413


async def test_repeated_identical_long_content_lengths_are_still_413() -> None:
    huge = "9" * 5000

    result = await call(limited, [b"{}"], [("content-length", huge), ("content-length", huge)])

    assert result.status == 413


HUGE_LIMIT = 10**18 + 5  # the limit has no upper bound, so it can exceed 10**18
huge_limited = RequestBodyLimitMiddleware(echo, max_bytes=HUGE_LIMIT)


@pytest.mark.parametrize(
    ("declared", "expected_status"),
    [
        (str(HUGE_LIMIT - 1), 200),
        (str(HUGE_LIMIT), 200),  # exactly the limit
        (str(HUGE_LIMIT + 1), 413),  # same number of digits, one more
        ("1" + "0" * 19, 413),  # one more digit
        ("9" * 19, 413),
        ("0" * 5000 + str(HUGE_LIMIT), 200),  # leading zeros do not change the value
        ("0" * 5000 + str(HUGE_LIMIT + 1), 413),
        ("9" * 5000, 413),
    ],
    ids=[
        "just-below",
        "exactly",
        "one-over-same-length",
        "one-more-digit",
        "19-nines",
        "zero-padded-exactly",
        "zero-padded-over",
        "5000-nines",
    ],
)
async def test_declared_lengths_are_compared_exactly_with_a_limit_above_10_18(
    declared: str, expected_status: int
) -> None:
    # The declared length only decides whether to refuse early; the real body is tiny.
    result = await call(huge_limited, [b"{}"], [("content-length", declared)])

    assert result.status == expected_status
    if expected_status == 413:
        assert result.json == {"detail": TOO_LARGE}
        assert result.chunks_read == 0
    else:
        assert result.json == echoed(b"{}")


async def test_repeated_identical_content_lengths_are_accepted() -> None:
    body = b"e" * 10

    result = await call(limited, [body], [("content-length", "10, 10")])

    assert result.status == 200
    assert result.json == echoed(body)


async def test_requests_without_a_body_pass_through() -> None:
    result = await call(limited, [], method="GET")

    assert result.status == 200
    assert result.json == echoed(b"")


async def test_non_http_scopes_are_not_touched() -> None:
    seen: list[str] = []

    async def lifespan_app(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(scope["type"])

    await RequestBodyLimitMiddleware(lifespan_app, max_bytes=1)({"type": "lifespan"}, None, None)

    assert seen == ["lifespan"]


# --- Through FastAPI -----------------------------------------------------------------------


class Item(BaseModel):
    name: str


def small_fastapi_app() -> FastAPI:
    api = FastAPI()

    @api.post("/echo")
    async def create(item: Item) -> dict[str, str]:
        return {"name": item.name}

    api.add_middleware(RequestBodyLimitMiddleware, max_bytes=LIMIT)
    return api


async def test_fastapi_answers_413_with_its_usual_error_format() -> None:
    """The limit is hit while FastAPI parses the body: still a clean 413, not 400/500."""
    padded = b'{"name": "' + b"n" * 200 + b'"}'

    result = await call(small_fastapi_app(), [padded[:60], padded[60:120], padded[120:]])

    assert result.status == 413
    assert result.json == {"detail": TOO_LARGE}  # nothing internal in the body
    assert result.content_type == "application/json"


async def test_fastapi_still_parses_bodies_under_the_limit() -> None:
    body = b'{"name": "ok"}'

    result = await call(small_fastapi_app(), [body[:5], body[5:]])

    assert result.status == 200
    assert result.json == {"name": "ok"}


def test_the_limit_sits_inside_cors_so_its_answers_carry_cors_headers() -> None:
    order = [middleware.cls for middleware in app.user_middleware]  # outermost first

    assert order.index(CORSMiddleware) < order.index(RequestBodyLimitMiddleware)
    assert dict(app.user_middleware[order.index(RequestBodyLimitMiddleware)].kwargs) == {
        "max_bytes": get_settings().max_request_body_bytes
    }


# --- The real application -------------------------------------------------------------------


def app_limit() -> int:
    return get_settings().max_request_body_bytes


async def test_normal_api_requests_still_work(
    make_client: ClientFactory, make_employee: EmployeeFactory
) -> None:
    employee = await make_employee()
    signed_in = await make_client(logged_in_as=employee.email)  # login (POST with body)

    health = await signed_in.get("/api/v1/health")
    availability = await signed_in.get(
        "/api/v1/availability", params={"date": at(10).date().isoformat()}
    )
    booking = await signed_in.post(
        "/api/v1/bookings",
        json={
            "title": "Sync",
            "description": "é" * 2000,
            "start_at": iso(at(10)),
            "end_at": iso(at(11)),
        },
    )

    assert health.status_code == 200
    assert availability.status_code == 200
    assert booking.status_code == 201  # the largest legitimate body is well within the limit
    assert booking.json()["description"] == "é" * 2000


async def test_an_oversized_login_is_refused_before_any_login_work(
    client: AsyncClient, make_employee: EmployeeFactory, db: AsyncSession
) -> None:
    await make_employee()
    padding = "p" * (app_limit() + 1)

    response = await client.post(
        "/api/v1/auth/login", json={"email": "layla@example.com", "password": padding}
    )

    assert response.status_code == 413
    assert response.json() == {"detail": TOO_LARGE}
    # Refused before the endpoint ran: no throttle counters, so no Argon2 either.
    assert await db.scalar(select(func.count()).select_from(LoginThrottle)) == 0


async def test_a_streamed_oversized_booking_is_refused(
    make_client: ClientFactory, make_employee: EmployeeFactory
) -> None:
    employee = await make_employee()
    signed_in = await make_client(logged_in_as=employee.email)
    chunk = b" " * 8192

    async def stream() -> AsyncIterator[bytes]:  # no Content-Length: chunked upload
        yield b'{"title": "x", "description": "'
        for _ in range(app_limit() // len(chunk) + 2):
            yield chunk
        yield b'"}'

    response = await signed_in.post(
        "/api/v1/bookings", content=stream(), headers={"content-type": "application/json"}
    )

    assert response.status_code == 413
    assert response.json() == {"detail": TOO_LARGE}


async def test_a_login_under_the_limit_is_unaffected(
    client: AsyncClient, make_employee: EmployeeFactory
) -> None:
    await make_employee()

    response = await client.post(
        "/api/v1/auth/login", json={"email": "layla@example.com", "password": TEST_PASSWORD}
    )

    assert response.status_code == 200
