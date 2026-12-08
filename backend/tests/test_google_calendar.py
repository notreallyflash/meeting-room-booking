"""Google Calendar sync (demo design G1) against a scripted fake of Google's HTTPS hosts.

No test here reaches Google: the `google` fixture replaces app.google_calendar._https,
and the one test of _https itself replaces http.client.HTTPSConnection.
"""

import http.client
import json
import logging
import re
import ssl
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app import config, google_calendar, main
from app.config import ROOT_DIR
from app.google_calendar import (
    BOOKING_ID_PROPERTY,
    CalendarError,
    CalendarSyncOff,
    EventDetails,
    GoogleCalendarSync,
    event_id,
    get_calendar_sync,
    load_oauth_client,
)
from app.main import app
from tests.conftest import make_settings

KUWAIT = ZoneInfo("Asia/Kuwait")
CALENDAR_ID = "abc123@group.calendar.google.com"
EVENTS_PATH = "/calendar/v3/calendars/abc123%40group.calendar.google.com/events"
CLIENT_ID = "test-client.apps.googleusercontent.com"
# Values that must never appear in a log line.
REFRESH_TOKEN = "refresh-token-never-logged"
CLIENT_SECRET = "client-secret-never-logged"
ACCESS_TOKEN = "access-token-never-logged"

BOOKING_ID = uuid.UUID("1b4e28ba-2fa1-11d2-883f-0016d3cca427")
EVENT_ID = "mrb1b4e28ba2fa111d2883f0016d3cca427"
DETAILS = EventDetails(
    booking_id=BOOKING_ID,
    title="Design review",
    start_at=datetime(2026, 12, 8, 10, 0, tzinfo=KUWAIT),
    end_at=datetime(2026, 12, 8, 11, 0, tzinfo=KUWAIT),
    room_name="Board Room",
)
TOKEN_OK = (200, {"access_token": ACCESS_TOKEN, "expires_in": 3599, "token_type": "Bearer"})


def google_error(status: int, reason: str) -> tuple[int, dict[str, object]]:
    """A Calendar API error reply, in Google's documented shape."""
    return status, {"error": {"code": status, "errors": [{"reason": reason}], "message": "x"}}


def event(booking_id: object = BOOKING_ID, status: str = "confirmed") -> dict[str, object]:
    return {
        "id": EVENT_ID,
        "status": status,
        "extendedProperties": {"private": {BOOKING_ID_PROPERTY: str(booking_id)}},
    }


@dataclass
class Call:
    host: str
    method: str
    path: str
    headers: dict[str, str]
    body: bytes | None


@dataclass
class FakeGoogle:
    """Answers each request with the next scripted reply (or raises it)."""

    calls: list[Call] = field(default_factory=list)
    replies: list[object] = field(default_factory=list)

    def reply(self, *replies: object) -> None:
        self.replies.extend(replies)

    def __call__(
        self, host: str, method: str, path: str, *, body: bytes | None, headers: dict[str, str]
    ) -> tuple[int, bytes]:
        self.calls.append(Call(host, method, path, dict(headers), body))
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        status, payload = reply  # type: ignore[misc]
        return status, payload if isinstance(payload, bytes) else json.dumps(payload).encode()


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()
    monkeypatch.setattr(google_calendar, "_https", fake)
    return fake


@pytest.fixture
def client_file(tmp_path: Path) -> Path:
    path = tmp_path / "client.json"
    path.write_text(
        json.dumps({"installed": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}}),
        encoding="utf-8",
    )
    return path


def google_settings(client_file: Path, **overrides: object) -> dict[str, object]:
    return {
        "google_calendar_id": CALENDAR_ID,
        "google_oauth_client_file": client_file,
        "google_oauth_refresh_token": REFRESH_TOKEN,
    } | overrides


@pytest.fixture
def sync(client_file: Path) -> GoogleCalendarSync:
    return GoogleCalendarSync(make_settings(**google_settings(client_file)))


# --- Event ids ------------------------------------------------------------------------


def test_the_event_id_is_fixed_per_booking_and_uses_only_allowed_characters() -> None:
    assert event_id(BOOKING_ID) == EVENT_ID == event_id(uuid.UUID(str(BOOKING_ID)))
    for _ in range(200):
        assert re.fullmatch(r"[a-v0-9]{5,1024}", event_id(uuid.uuid4()))


# --- Creating events ------------------------------------------------------------------


async def test_an_event_is_created_with_a_fresh_access_token(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, (200, event()))

    assert await sync.ensure_event(DETAILS) == "synced"

    token_request, insert = google.calls
    assert (token_request.host, token_request.method, token_request.path) == (
        "oauth2.googleapis.com",
        "POST",
        "/token",
    )
    assert parse_qs((token_request.body or b"").decode()) == {
        "grant_type": ["refresh_token"],
        "refresh_token": [REFRESH_TOKEN],
        "client_id": [CLIENT_ID],
        "client_secret": [CLIENT_SECRET],
    }
    assert (insert.host, insert.method, insert.path) == (
        "www.googleapis.com",
        "POST",
        EVENTS_PATH,
    )
    assert insert.headers["Authorization"] == f"Bearer {ACCESS_TOKEN}"
    # Title, room, times and the booking id: nothing about the booker, no description.
    assert json.loads(insert.body or b"") == {
        "id": EVENT_ID,
        "summary": "Design review",
        "location": "Board Room",
        "start": {"dateTime": "2026-12-08T10:00:00+03:00", "timeZone": "Asia/Kuwait"},
        "end": {"dateTime": "2026-12-08T11:00:00+03:00", "timeZone": "Asia/Kuwait"},
        "extendedProperties": {"private": {BOOKING_ID_PROPERTY: str(BOOKING_ID)}},
    }


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        (event(), "synced"),  # this booking's live event: the earlier create got through
        (event(status="cancelled"), "failed"),  # deleted in Google: not quietly accepted
        (event(booking_id=uuid.uuid4()), "failed"),  # someone else's event
        ({"id": EVENT_ID, "status": "confirmed"}, "failed"),  # not made by this app
    ],
)
async def test_a_duplicate_create_counts_only_for_this_bookings_live_event(
    sync: GoogleCalendarSync, google: FakeGoogle, existing: dict[str, object], expected: str
) -> None:
    google.reply(TOKEN_OK, google_error(409, "duplicate"), (200, existing))

    assert await sync.ensure_event(DETAILS) == expected

    read = google.calls[2]
    assert (read.method, read.path) == ("GET", f"{EVENTS_PATH}/{EVENT_ID}")
    assert len(google.calls) == 3  # never a second create


async def test_a_duplicate_create_fails_when_the_existing_event_cannot_be_read(
    sync: GoogleCalendarSync, google: FakeGoogle
) -> None:
    google.reply(TOKEN_OK, google_error(409, "duplicate"), google_error(500, "backendError"))

    assert await sync.ensure_event(DETAILS) == "failed"


@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 503])
async def test_a_refused_create_is_reported_as_failed(
    sync: GoogleCalendarSync, google: FakeGoogle, status: int
) -> None:
    google.reply(TOKEN_OK, google_error(status, "rateLimitExceeded"))

    assert await sync.ensure_event(DETAILS) == "failed"
    assert len(google.calls) == 2


async def test_an_expired_refresh_token_fails_and_the_log_says_how_to_fix_it(
    sync: GoogleCalendarSync, google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    google.reply((400, {"error": "invalid_grant", "error_description": "Token expired"}))

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        assert await sync.ensure_event(DETAILS) == "failed"

    assert "invalid_grant" in caplog.text
    assert "scripts/google_connect.py" in caplog.text
    assert len(google.calls) == 1  # no Calendar API call without an access token


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timed out"),
        ConnectionRefusedError(),
        ssl.SSLError("certificate verify failed"),
        http.client.RemoteDisconnected("closed"),
    ],
)
async def test_network_failures_are_reported_not_raised(
    sync: GoogleCalendarSync, google: FakeGoogle, error: Exception
) -> None:
    google.reply(error)
    assert await sync.ensure_event(DETAILS) == "failed"

    google.reply(TOKEN_OK, error)
    assert await sync.remove_event(BOOKING_ID) == "failed"


# --- Deleting events ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ((204, b""), "synced"),
        ((200, b""), "synced"),
        (google_error(410, "deleted"), "synced"),  # already deleted: nothing left to do
        (google_error(403, "forbidden"), "failed"),
        (google_error(500, "backendError"), "failed"),
    ],
)
async def test_deleting_an_event_is_idempotent(
    sync: GoogleCalendarSync, google: FakeGoogle, reply: object, expected: str
) -> None:
    google.reply(TOKEN_OK, reply)

    assert await sync.remove_event(BOOKING_ID) == expected

    delete = google.calls[1]
    assert (delete.method, delete.path) == ("DELETE", f"{EVENTS_PATH}/{EVENT_ID}")
    assert delete.headers["Authorization"] == f"Bearer {ACCESS_TOKEN}"


@pytest.mark.parametrize(("calendar_status", "expected"), [(200, "synced"), (404, "failed")])
async def test_a_missing_event_counts_as_deleted_only_if_the_calendar_is_readable(
    sync: GoogleCalendarSync, google: FakeGoogle, calendar_status: int, expected: str
) -> None:
    """Google answers 404 both for an event that was never created and for a calendar
    that cannot be reached; only the first means the event is gone."""
    google.reply(TOKEN_OK, google_error(404, "notFound"), (calendar_status, {"items": []}))

    assert await sync.remove_event(BOOKING_ID) == expected

    check = google.calls[2]
    assert (check.method, check.path) == ("GET", f"{EVENTS_PATH}?maxResults=1")


# --- Logging --------------------------------------------------------------------------


async def test_tokens_secrets_and_event_content_never_reach_the_log(
    sync: GoogleCalendarSync, google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    echo = f"{REFRESH_TOKEN} {ACCESS_TOKEN} {CLIENT_SECRET} Design review"
    with caplog.at_level(logging.DEBUG):
        google.reply(TOKEN_OK, (200, event()))
        await sync.ensure_event(DETAILS)
        google.reply(TOKEN_OK, (500, {"error": {"message": echo, "errors": [{"reason": echo}]}}))
        await sync.ensure_event(DETAILS)
        google.reply((400, {"error": "invalid_grant", "error_description": echo}))
        await sync.remove_event(BOOKING_ID)

    for secret in (REFRESH_TOKEN, ACCESS_TOKEN, CLIENT_SECRET, "Design review", "Board Room"):
        assert secret not in caplog.text
    assert str(BOOKING_ID) in caplog.text  # enough to find the booking


# --- Configuration --------------------------------------------------------------------


async def test_with_sync_off_nothing_is_sent(google: FakeGoogle) -> None:
    off = get_calendar_sync(make_settings())

    assert isinstance(off, CalendarSyncOff)
    assert await off.ensure_event(DETAILS) == "disabled"
    assert await off.remove_event(BOOKING_ID) == "disabled"
    assert google.calls == []


def test_all_three_settings_turn_sync_on(client_file: Path) -> None:
    settings = make_settings(**google_settings(client_file))

    assert settings.google_calendar_enabled
    assert isinstance(get_calendar_sync(settings), GoogleCalendarSync)


@pytest.mark.parametrize(
    "missing", ["google_calendar_id", "google_oauth_client_file", "google_oauth_refresh_token"]
)
def test_the_three_settings_go_together(client_file: Path, missing: str) -> None:
    with pytest.raises(ValidationError, match="must be set together") as caught:
        make_settings(**google_settings(client_file, **{missing: None}))

    assert REFRESH_TOKEN not in str(caught.value)


def test_the_client_file_may_not_be_inside_the_repository() -> None:
    inside = ROOT_DIR / "backend" / "client_secret.json"

    with pytest.raises(ValidationError, match="outside the repository"):
        make_settings(**google_settings(inside))


def inside_spellings(root: Path) -> list[str]:
    """Other names for a file in root, including ones resolve() leaves alone on Windows."""
    target = str(root / "client.json")
    if sys.platform != "win32":
        return [str(root / "sub" / ".." / "client.json")]
    extended = "\\\\?\\" + target  # \\?\C:\...
    share = "\\\\localhost\\" + target[0] + "$" + target[2:]  # \\localhost\C$\...
    return [extended, share]


def test_the_client_file_may_not_be_inside_the_repository_under_another_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    (repository / "sub").mkdir(parents=True)
    (repository / "client.json").write_text("{}")
    monkeypatch.setattr(config, "ROOT_DIR", repository)

    for spelling in inside_spellings(repository):
        with pytest.raises(ValidationError, match="outside the repository"):
            make_settings(**google_settings(Path(spelling)))
    make_settings(**google_settings(tmp_path / "outside.json"))  # outside: accepted


def test_the_refresh_token_is_masked_in_settings_output(client_file: Path) -> None:
    settings = make_settings(**google_settings(client_file))

    assert REFRESH_TOKEN not in repr(settings)
    assert REFRESH_TOKEN not in str(settings.model_dump())


def test_the_client_file_must_be_a_desktop_app_client(tmp_path: Path) -> None:
    web = tmp_path / "web.json"
    web.write_text(json.dumps({"web": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}}))
    broken = tmp_path / "broken.json"
    broken.write_text(f"not json {CLIENT_SECRET}")

    with pytest.raises(CalendarError, match="Desktop app") as wrong_type:
        load_oauth_client(web)
    with pytest.raises(CalendarError, match="cannot be read") as unreadable:
        load_oauth_client(broken)
    with pytest.raises(CalendarError, match="cannot be read"):
        load_oauth_client(tmp_path / "missing.json")

    assert CLIENT_SECRET not in str(wrong_type.value)
    assert CLIENT_SECRET not in str(unreadable.value)


def test_a_desktop_app_client_file_is_read(client_file: Path) -> None:
    client = load_oauth_client(client_file)

    assert (client.client_id, client.client_secret) == (CLIENT_ID, CLIENT_SECRET)


async def test_the_api_does_not_start_with_an_unusable_client_file(
    tmp_path: Path, client_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unusable = tmp_path / "unusable.json"
    unusable.write_text(json.dumps({"web": {"client_secret": CLIENT_SECRET}}))
    monkeypatch.setattr(main, "get_settings", lambda: make_settings(**google_settings(unusable)))

    with pytest.raises(RuntimeError, match="Desktop app") as error:
        async with main.lifespan(app):
            pass
    assert CLIENT_SECRET not in str(error.value)

    monkeypatch.setattr(main, "get_settings", lambda: make_settings(**google_settings(client_file)))
    async with main.lifespan(app):  # starts with a usable one
        pass


# --- The HTTPS layer ------------------------------------------------------------------


def test_requests_go_over_verified_tls_to_the_named_host(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class Response:
        status = 200

        def read(self, limit: int) -> bytes:
            seen["read_limit"] = limit
            return b"{}"

    class Connection:
        def __init__(self, host: str, timeout: float, context: ssl.SSLContext) -> None:
            seen.update(host=host, timeout=timeout, context=context)

        def request(self, method: str, path: str, body: bytes | None, headers: dict) -> None:
            seen.update(method=method, path=path)

        def getresponse(self) -> Response:
            return Response()

        def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(google_calendar.http.client, "HTTPSConnection", Connection)

    reply = google_calendar._https("www.googleapis.com", "GET", "/x", body=None, headers={})

    assert reply == (200, b"{}")
    context = seen["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert seen["host"] == "www.googleapis.com"
    assert seen["timeout"] == google_calendar.HTTP_TIMEOUT_SECONDS
    assert seen["read_limit"] == google_calendar.REPLY_MAX_BYTES
    assert seen["closed"] is True
