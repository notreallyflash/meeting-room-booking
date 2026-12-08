"""Google Calendar sync for the demo: design G1 (README, "Google Calendar").

One central Google account and one dedicated calendar (GOOGLE_CALENDAR_ID). A confirmed
booking gets one event; cancelling the booking deletes it. Off unless all three
GOOGLE_* settings are set.

An event holds the booking's title, its room's name, its start and end, and the
booking id as private metadata. Nothing about the booker (name or email) and never
the booking's description is sent to Google.

Deliberate G1 (demo-only) limits; the durable design is G2/G3 (docs/V2_SPEC.md B.5):

- No sync state is stored. Creating or cancelling a booking saves it first, then calls
  Google once, and the API answers with the outcome as calendar_sync. A failure is
  logged (never a token or the event's content) and shown to the booker, but nothing
  remembers it afterwards: it is put right only by POST
  /api/v1/bookings/{id}/calendar-sync. Durable sync and reconciliation (an outbox and
  stored per-event state) need a migration and are not in this module.
- Idempotency is best effort. The event id is derived from the booking id, so a
  repeated create is normally refused by Google with 409, and the existing event is
  read and checked before the create counts as done. Google does not guarantee that
  an id collision is always detected at creation time, so a duplicate event cannot be
  ruled out completely.
- An event deleted by hand in Google Calendar is not recreated: re-syncing its
  confirmed booking reports "failed" (its id stays taken by the deleted event).
- A create and a cancel of the same booking running at the same moment can leave an
  event for a cancelled booking; re-syncing the booking removes it.
- No access token is kept between calls. Each sync exchanges the refresh token for a
  new access token: one more request, and no credential or state held in memory.
- Events have no guests, so Google sends no invitations; sendUpdates is left at its
  default rather than set to "none", which Google warns can stop events syncing.

Only the standard library, like app.mail: http.client never follows redirects, so the
tokens can only ever reach Google's two hosts, over TLS with verified certificates.
Sending blocks, so it runs on a worker thread.
"""

import asyncio
import http.client
import json
import logging
import re
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Protocol
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from fastapi import Depends

from app.config import AppSettings, Settings

# Least privilege: events on calendars the account owns, nothing else.
SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
TOKEN_HOST = "oauth2.googleapis.com"
TOKEN_PATH = "/token"
API_HOST = "www.googleapis.com"
# Per request. A sync makes at most three, while the booker waits for the answer.
HTTP_TIMEOUT_SECONDS = 8
REPLY_MAX_BYTES = 64 * 1024
# Event ids may use only a-v and 0-9 (base32hex), 5 to 1024 characters.
EVENT_ID_PREFIX = "mrb"
# Stored on each event, so an existing event can be recognised as this booking's.
BOOKING_ID_PROPERTY = "mrb_booking_id"

# synced: the calendar now matches the booking. failed: it may not; the booking itself
# is saved either way. disabled: Google Calendar sync is off.
SyncStatus = Literal["synced", "failed", "disabled"]

# Through uvicorn's logger, like app.mail: under uvicorn only its loggers have a handler.
logger = logging.getLogger("uvicorn.error")
# Google's error reasons ("invalid_grant", "duplicate", "rateLimitExceeded" ...). Anything
# else in a reply is never logged.
_REASON = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


class CalendarError(Exception):
    """A sync step failed. The message is safe to log: no token, no event content."""


def event_id(booking_id: uuid.UUID) -> str:
    """The booking's event id: "mrb" and its 32 hex digits, all within a-v and 0-9."""
    return EVENT_ID_PREFIX + booking_id.hex


@dataclass(frozen=True)
class EventDetails:
    """Everything an event is made from. Deliberately no booker and no description."""

    booking_id: uuid.UUID
    title: str
    start_at: datetime
    end_at: datetime
    room_name: str


@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    client_secret: str


def load_oauth_client(path: Path) -> OAuthClient:
    """The id and secret of Google's "Desktop app" OAuth client, from its JSON file.

    Errors describe the problem, never the file's content.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise CalendarError("GOOGLE_OAUTH_CLIENT_FILE cannot be read as a JSON file") from None
    installed = data.get("installed") if isinstance(data, dict) else None
    client_id = installed.get("client_id") if isinstance(installed, dict) else None
    secret = installed.get("client_secret") if isinstance(installed, dict) else None
    if not (isinstance(client_id, str) and client_id and isinstance(secret, str) and secret):
        raise CalendarError(
            "GOOGLE_OAUTH_CLIENT_FILE must be the JSON file of a Google OAuth client "
            "of type 'Desktop app'"
        )
    return OAuthClient(client_id, secret)


def _https(
    host: str, method: str, path: str, *, body: bytes | None, headers: dict[str, str]
) -> tuple[int, bytes]:
    connection = http.client.HTTPSConnection(
        host, timeout=HTTP_TIMEOUT_SECONDS, context=ssl.create_default_context()
    )
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(REPLY_MAX_BYTES)
    finally:
        connection.close()


def _json_object(reply: bytes) -> dict[str, object]:
    try:
        body = json.loads(reply.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _reason(reply: bytes) -> str:
    """Google's error reason from a reply, only if it looks like one."""
    error = _json_object(reply).get("error")
    candidates: list[object] = []
    if isinstance(error, str):  # OAuth: {"error": "invalid_grant", ...}
        candidates.append(error)
    elif isinstance(error, dict):  # Calendar API: {"error": {"errors": [{"reason": ...}]}}
        errors = error.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            candidates.append(errors[0].get("reason"))
        candidates.append(error.get("status"))
    for candidate in candidates:
        if isinstance(candidate, str) and _REASON.fullmatch(candidate):
            return candidate
    return "unknown"


def _private_booking_id(event: dict[str, object]) -> object:
    properties = event.get("extendedProperties")
    private = properties.get("private") if isinstance(properties, dict) else None
    return private.get(BOOKING_ID_PROPERTY) if isinstance(private, dict) else None


class CalendarSync(Protocol):
    async def ensure_event(self, details: EventDetails) -> SyncStatus: ...

    async def remove_event(self, booking_id: uuid.UUID) -> SyncStatus: ...


class CalendarSyncOff:
    """Sync is off (GOOGLE_* unset): nothing is sent anywhere, and the API says so."""

    async def ensure_event(self, details: EventDetails) -> SyncStatus:
        return "disabled"

    async def remove_event(self, booking_id: uuid.UUID) -> SyncStatus:
        return "disabled"


class GoogleCalendarSync:
    """The Google Calendar API. Never raises: every failure becomes "failed", logged."""

    def __init__(self, settings: Settings) -> None:
        # Built only when all three settings are set (get_calendar_sync).
        calendar = quote(settings.google_calendar_id or "", safe="")
        self._events_path = f"/calendar/v3/calendars/{calendar}/events"
        self._client_file = settings.google_oauth_client_file
        self._refresh_token = settings.google_oauth_refresh_token
        self._timezone = settings.office_timezone

    async def ensure_event(self, details: EventDetails) -> SyncStatus:
        return await self._run("create", details.booking_id, self._ensure, details)

    async def remove_event(self, booking_id: uuid.UUID) -> SyncStatus:
        return await self._run("delete", booking_id, self._remove, booking_id)

    async def _run[T](
        self, action: str, booking_id: uuid.UUID, step: Callable[[T], None], argument: T
    ) -> SyncStatus:
        try:
            await asyncio.to_thread(step, argument)
        except CalendarError as error:
            logger.warning(
                "Google Calendar %s failed for booking %s: %s", action, booking_id, error
            )
            return "failed"
        except (OSError, http.client.HTTPException) as error:  # timeout, TLS, DNS, refused
            logger.warning(
                "Google Calendar %s failed for booking %s: %s",
                action,
                booking_id,
                type(error).__name__,
            )
            return "failed"
        logger.info("Google Calendar %s done for booking %s", action, booking_id)
        return "synced"

    def _access_token(self) -> str:
        if self._client_file is None or self._refresh_token is None:
            raise CalendarError("Google Calendar sync is not configured")
        client = load_oauth_client(self._client_file)
        form = urlencode(
            {
                "grant_type": "refresh_token",
                "refresh_token": self._refresh_token.get_secret_value(),
                "client_id": client.client_id,
                "client_secret": client.client_secret,
            }
        ).encode("ascii")
        status, reply = _https(
            TOKEN_HOST,
            "POST",
            TOKEN_PATH,
            body=form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
        )
        if status != 200:
            reason = _reason(reply)
            hint = (
                " (the refresh token expired or was revoked: run scripts/google_connect.py again)"
                if reason == "invalid_grant"
                else ""
            )
            raise CalendarError(f"token refresh answered {status} {reason}{hint}")
        token = _json_object(reply).get("access_token")
        if not (isinstance(token, str) and token):
            raise CalendarError("token refresh answered without an access token")
        return token

    def _call(
        self, token: str, method: str, path: str, body: dict[str, object] | None = None
    ) -> tuple[int, bytes]:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        return _https(API_HOST, method, path, body=data, headers=headers)

    def _event(self, details: EventDetails) -> dict[str, object]:
        """The event: title, room, times and the booking id; nothing about the booker."""
        tz = ZoneInfo(self._timezone)  # times in office time, matching timeZone
        start, end = details.start_at.astimezone(tz), details.end_at.astimezone(tz)
        return {
            "id": event_id(details.booking_id),
            "summary": details.title,
            "location": details.room_name,
            "start": {"dateTime": start.isoformat(), "timeZone": tz.key},
            "end": {"dateTime": end.isoformat(), "timeZone": tz.key},
            "extendedProperties": {"private": {BOOKING_ID_PROPERTY: str(details.booking_id)}},
        }

    def _ensure(self, details: EventDetails) -> None:
        token = self._access_token()
        status, reply = self._call(token, "POST", self._events_path, self._event(details))
        if 200 <= status < 300:
            return
        if status != 409:
            raise CalendarError(f"creating the event answered {status} {_reason(reply)}")
        # 409: an event with this id exists. Done only if it is this booking's, and live
        # (best effort: Google may not detect every id collision at creation time).
        status, reply = self._call(
            token, "GET", f"{self._events_path}/{event_id(details.booking_id)}"
        )
        if status != 200:
            raise CalendarError(f"the event id is taken, and reading it answered {status}")
        existing = _json_object(reply)
        if _private_booking_id(existing) != str(details.booking_id):
            raise CalendarError("the event id is taken by an event that is not this booking's")
        if existing.get("status") == "cancelled":
            # Deleted by hand in Google. G1 does not recreate it (module docstring).
            raise CalendarError("this booking's event was deleted in Google Calendar")

    def _remove(self, booking_id: uuid.UUID) -> None:
        token = self._access_token()
        status, reply = self._call(token, "DELETE", f"{self._events_path}/{event_id(booking_id)}")
        # 410: already deleted. Either way the event is gone.
        if 200 <= status < 300 or status == 410:
            return
        if status == 404:
            # Never created (its create failed), or the calendar itself is not reachable:
            # Google answers 404 for both. Only a readable calendar means "no event".
            check, _ = self._call(token, "GET", f"{self._events_path}?maxResults=1")
            if check == 200:
                return
            raise CalendarError(f"the calendar cannot be read (answered {check})")
        raise CalendarError(f"deleting the event answered {status} {_reason(reply)}")


def get_calendar_sync(settings: AppSettings) -> CalendarSync:
    if settings.google_calendar_enabled:
        return GoogleCalendarSync(settings)
    return CalendarSyncOff()


AppCalendarSync = Annotated[CalendarSync, Depends(get_calendar_sync)]
