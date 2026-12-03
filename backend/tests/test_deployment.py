"""Hosted-deployment behaviour: the web app served from the API's origin, liveness,
HSTS and API documentation settings. No database is needed for these tests.
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app import main
from app.db import get_session
from app.frontend import CONTENT_SECURITY_POLICY
from tests.conftest import make_settings

INDEX = "<!doctype html><title>Meeting Room Booking</title><div id=root></div>"
SCRIPT = "console.log('app')"
SECRET = "THIS-FILE-IS-OUTSIDE-THE-BUILD"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    """A fake Vite build, with a secret file next to (outside) it."""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX, encoding="utf-8")
    (folder / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (folder / "assets" / "index-Ab12Cd.js").write_text(SCRIPT, encoding="utf-8")
    (folder / "assets" / "index-Ef34Gh.css").write_text("body{}", encoding="utf-8")
    (tmp_path / "secret.txt").write_text(SECRET, encoding="utf-8")
    return folder


AppFactory = Callable[..., FastAPI]


@pytest.fixture
def build_app(monkeypatch: pytest.MonkeyPatch) -> AppFactory:
    """A fresh app built by create_app() with the given settings."""

    def build(**overrides: object) -> FastAPI:
        settings = make_settings(**overrides)
        monkeypatch.setattr(main, "get_settings", lambda: settings)
        return main.create_app()

    return build


@pytest.fixture
async def web(build_app: AppFactory, dist: Path) -> AsyncIterator[AsyncClient]:
    """A client for an app that serves the fake build."""
    app = build_app(frontend_dist_dir=dist)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://t") as http:
        yield http


async def raw_get(app: FastAPI, path: str, method: str = "GET") -> tuple[int, bytes]:
    """Sends `path` exactly as given (httpx would normalise ../ before sending)."""
    messages: list[dict] = []
    requested = False

    async def receive() -> dict:
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # the client stays connected until the response ends
        raise AssertionError("unreachable")

    async def send(message: dict) -> None:
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode("latin-1", errors="replace"),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"t")],
        "client": ("203.0.113.9", 50000),
        "server": ("t", 443),
    }
    await app(scope, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, body


# --- Single-page app routes ------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/", "/login", "/signup", "/bookings", "/register/complete", "/register/complete/", "/x/y"],
)
async def test_every_page_route_answers_index_html(web: AsyncClient, path: str) -> None:
    response = await web.get(path)

    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "same-origin"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-cache"  # never an old build


async def test_a_page_with_a_query_string_still_answers_index_html(web: AsyncClient) -> None:
    response = await web.get("/", params={"date": "2026-12-31"})
    assert (response.status_code, response.text) == (200, INDEX)


async def test_head_on_a_page_answers_without_a_body(web: AsyncClient) -> None:
    response = await web.head("/login")
    assert response.status_code == 200
    assert response.content == b""


async def test_hashed_assets_are_served_with_their_type_and_cached_for_good(
    web: AsyncClient,
) -> None:
    script = await web.get("/assets/index-Ab12Cd.js")
    style = await web.get("/assets/index-Ef34Gh.css")
    icon = await web.get("/favicon.svg")

    assert (script.status_code, script.text) == (200, SCRIPT)
    assert script.headers["content-type"].startswith("text/javascript")
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert style.headers["content-type"].startswith("text/css")
    assert icon.headers["content-type"] == "image/svg+xml"
    assert icon.headers["cache-control"] == "no-cache"  # not hashed: revalidated


@pytest.mark.parametrize("path", ["/assets/index-OLD.js", "/missing.png", "/robots.txt"])
async def test_a_missing_file_is_a_404_not_the_page(web: AsyncClient, path: str) -> None:
    response = await web.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


async def test_the_fragment_of_a_registration_link_never_reaches_the_server(
    web: AsyncClient,
) -> None:
    # httpx, like browsers, does not send the #fragment: the request is for the path only.
    response = await web.get("https://t/register/complete#secret-token")
    assert response.status_code == 200
    assert response.request.url.raw_path == b"/register/complete"


# --- API paths are never swallowed --------------------------------------------------


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])
@pytest.mark.parametrize("path", ["/api", "/api/", "/api/v1", "/api/v1/nope", "/api/v2/x"])
async def test_unknown_api_paths_answer_json_404(web: AsyncClient, method: str, path: str) -> None:
    response = await web.request(method, path)

    assert response.status_code == 404
    if method != "HEAD":
        assert response.json() == {"detail": "Not Found"}
    assert INDEX not in response.text
    # The API keeps its own, unchanged headers.
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'"
    assert response.headers["cache-control"] == "no-store"


async def test_known_api_routes_keep_their_behaviour(web: AsyncClient) -> None:
    live = await web.get("/api/v1/health/live")
    me = await web.get("/api/v1/auth/me")
    wrong_method = await web.put("/api/v1/bookings/00000000-0000-0000-0000-000000000000")

    assert (live.status_code, live.json()) == (200, {"status": "ok"})
    assert live.headers["content-type"] == "application/json"
    assert me.status_code == 401
    assert wrong_method.status_code == 405  # as before: never the page, never a 404


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
async def test_changes_to_page_paths_are_refused(web: AsyncClient, method: str) -> None:
    response = await web.request(method, "/login")
    assert response.status_code == 404
    assert INDEX not in response.text


async def test_foreign_origin_posts_are_still_refused_with_the_frontend_on(
    web: AsyncClient,
) -> None:
    response = await web.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "x"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403


# --- Path traversal ------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/assets/../../secret.txt",
        "/assets/../../../secret.txt",
        "/./../secret.txt",
        "//../secret.txt",
        "/..\\secret.txt",
        "/assets\\..\\..\\secret.txt",
        "/%2e%2e/secret.txt",  # left encoded: refused as a missing file
        "/secret.txt\x00.js",
        "/C:/Windows/win.ini",
        "/etc/passwd",
    ],
)
async def test_nothing_outside_the_build_can_be_read(
    build_app: AppFactory, dist: Path, path: str
) -> None:
    app = build_app(frontend_dist_dir=dist)

    status, body = await raw_get(app, path)

    assert SECRET.encode() not in body
    # Either refused, or (for a path without a file extension) the app's page.
    assert status == 404 or body == INDEX.encode(), (status, body[:80])


async def test_a_symbolic_link_out_of_the_build_is_not_followed(
    build_app: AppFactory, dist: Path
) -> None:
    link = dist / "assets" / "leak.txt"
    try:
        os.symlink(dist.parent / "secret.txt", link)
    except (OSError, NotImplementedError):
        pytest.skip("this system does not allow creating symbolic links")
    app = build_app(frontend_dist_dir=dist)

    status, body = await raw_get(app, "/assets/leak.txt")

    assert status == 404
    assert SECRET.encode() not in body


# --- Without a build (local development): unchanged -------------------------------------


async def test_without_a_build_only_the_api_is_served(build_app: AppFactory) -> None:
    app = build_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://t") as http:
        page = await http.get("/login")
        live = await http.get("/api/v1/health/live")

    assert page.status_code == 404
    assert live.status_code == 200


def test_the_build_folder_must_contain_index_html(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(frontend_dist_dir=tmp_path)
    assert "FRONTEND_DIST_DIR" in str(error.value)


# --- Documentation and HSTS -----------------------------------------------------------


async def test_documentation_can_be_switched_off(build_app: AppFactory, dist: Path) -> None:
    on = build_app()
    off = build_app(api_docs_enabled=False)
    off_with_web = build_app(api_docs_enabled=False, frontend_dist_dir=dist)

    async with AsyncClient(transport=ASGITransport(app=on), base_url="https://t") as http:
        assert (await http.get("/docs")).status_code == 200
        assert (await http.get("/openapi.json")).status_code == 200
    async with AsyncClient(transport=ASGITransport(app=off), base_url="https://t") as http:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert (await http.get(path)).status_code == 404, path
    async with AsyncClient(transport=ASGITransport(app=off_with_web), base_url="https://t") as http:
        schema = await http.get("/openapi.json")
        docs = await http.get("/docs")
    assert schema.status_code == 404
    assert docs.text == INDEX  # just a page of the app now; no API description


async def test_hsts_is_only_sent_when_configured(build_app: AppFactory) -> None:
    default = build_app()
    hsts = build_app(hsts_seconds=31_536_000)

    async with AsyncClient(transport=ASGITransport(app=default), base_url="https://t") as http:
        assert "strict-transport-security" not in (await http.get("/api/v1/health/live")).headers
    async with AsyncClient(transport=ASGITransport(app=hsts), base_url="https://t") as http:
        response = await http.get("/api/v1/health/live")
    assert response.headers["strict-transport-security"] == "max-age=31536000"


# --- Liveness -------------------------------------------------------------------------


async def test_liveness_never_touches_the_database(build_app: AppFactory) -> None:
    app = build_app()

    async def no_database() -> AsyncIterator[None]:
        raise AssertionError("the liveness check opened a database session")
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = no_database
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://t") as http:
        response = await http.get("/api/v1/health/live")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


async def test_liveness_needs_no_sign_in_and_reveals_nothing(build_app: AppFactory) -> None:
    app = build_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://t") as http:
        response = await http.get("/api/v1/health/live")
    assert json.loads(response.content) == {"status": "ok"}


# --- Client-address trust in the deployment files (DEPLOYMENT.md, section 3) -------------

REPO = Path(__file__).resolve().parents[2]


def render_env_vars() -> dict[str, str | None]:
    """render.yaml's envVars: key -> literal value (None for sync/generateValue entries)."""
    found: dict[str, str | None] = {}
    key = None
    for line in (REPO / "render.yaml").read_text(encoding="utf-8").splitlines():
        stripped = line.split("#", 1)[0].strip()
        if stripped.startswith("- key:"):
            key = stripped.removeprefix("- key:").strip()
            found[key] = None
        elif key and stripped.startswith("value:"):
            found[key] = stripped.removeprefix("value:").strip().strip("\"'")
    return found


def test_render_blueprint_is_read_as_expected() -> None:
    env = render_env_vars()
    assert env["SESSION_COOKIE_SECURE"] == "true"  # the parser above sees literal values
    assert "DATABASE_URL" in env and env["DATABASE_URL"] is None


def test_deployment_never_trusts_forwarded_for_headers_wholesale() -> None:
    env = render_env_vars()
    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    instructions = "\n".join(
        line for line in dockerfile.splitlines() if not line.lstrip().startswith("#")
    )
    # Uvicorn keeps its default (loopback only): no forwarded header from a remote peer.
    assert "FORWARDED_ALLOW_IPS" not in env
    assert "FORWARDED_ALLOW_IPS" not in instructions
    assert "--forwarded-allow-ips" not in instructions
    # The app's X-Forwarded-For trust is not configured by the deployment files.
    assert "TRUSTED_PROXIES" not in env
    assert "TRUSTED_PROXIES" not in instructions


def test_client_ip_header_in_the_blueprint_can_only_be_the_edge_header() -> None:
    env = render_env_vars()
    instructions = (REPO / "Dockerfile").read_text(encoding="utf-8")
    assert "CLIENT_IP_HEADER=" not in instructions  # decided per deployment, not baked in
    if "CLIENT_IP_HEADER" in env:  # off until verified in production (section 3)
        assert env["CLIENT_IP_HEADER"] == "cf-connecting-ip"
        assert "TRUSTED_PROXIES" not in env
