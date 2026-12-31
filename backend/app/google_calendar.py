"""Google Calendar API calls for booking sync (README, "Google Calendar").

One central Google account and one dedicated calendar (GOOGLE_CALENDAR_ID). A confirmed
booking gets one event; cancelling the booking deletes it. Off unless all three
GOOGLE_* settings are set.

An event holds the booking's title, its room's name, its start and end, and the
booking id as private metadata. Nothing about the booker (name or email) and never
the booking's description is sent to Google.

This module only talks to Google: one attempt to make an event present or absent,
reported as an Outcome. What must happen, when, and by which process is decided by
app.calendar_sync (design G1.5), which stores each booking's sync state and retries.

Limits that remain (the durable design is G2/G3, docs/V2_SPEC.md B.5):

- Idempotency is best effort. The event id is derived from the booking id, so a
  repeated create is normally refused by Google with 409, and the existing event is
  read and checked before the create counts as done. Google does not guarantee that
  an id collision is always detected at creation time, so a duplicate event cannot be
  ruled out completely.
- An event deleted by hand in Google Calendar (F2) is found by the worker's periodic
  presence checks (app.calendar_sync) or by any re-sync. It is restored, under the same
  id, only when GOOGLE_CALENDAR_RESTORE_DELETED is on and the booking has not ended;
  otherwise its booking reports "failed". Restoring is an update of the deleted
  event back to status "confirmed": not yet verified against the real Google API
  (README, "Events deleted by hand"), so the setting is off by default.
- A create and a cancel of the same booking running at the same moment can leave an
  event for a cancelled booking; re-syncing the booking removes it.
- Access tokens are cached in memory, per process, until shortly before they
  expire, and dropped at once if Google answers 401. The cache is keyed by a hash;
  the refresh token itself stays only in the settings.
- Events have no guests, so Google sends no invitations; sendUpdates is left at its
  default rather than set to "none", which Google warns can stop events syncing.

Only the standard library, like app.mail: http.client never follows redirects, so the
tokens can only ever reach Google's two hosts, over TLS with verified certificates.
Sending blocks, so it runs on a worker thread.
"""

import asyncio
import hashlib
import http.client
import json
import logging
import re
import ssl
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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
# Per request (connect, send, each read). An attempt makes at most four: a token
# refresh, the call, the call again after a 401, and a check (GET).
HTTP_TIMEOUT_SECONDS = 8
# A cached access token is used only until this long before Google says it expires.
TOKEN_EXPIRY_MARGIN_SECONDS = 120
# How long a thread waits for another thread's token refresh before giving up (a
# retryable failure). A refresh is one request: connect, send and read, each up to
# HTTP_TIMEOUT_SECONDS.
REFRESH_WAIT_SECONDS = 3 * HTTP_TIMEOUT_SECONDS
REPLY_MAX_BYTES = 64 * 1024
# Event ids may use only a-v and 0-9 (base32hex), 5 to 1024 characters.
EVENT_ID_PREFIX = "mrb"
# Stored on each event, so an existing event can be recognised as this booking's.
BOOKING_ID_PROPERTY = "mrb_booking_id"

# What a booking's calendar_sync says in API answers (app.calendar_sync):
# synced: the calendar matches the booking. pending: not yet; it is retried
# automatically. failed: retrying stopped (attempts used up, or an error retrying
# cannot fix); a manual retry starts again. disabled: Google Calendar sync is off.
# The booking itself is saved in every case.
SyncStatus = Literal["synced", "pending", "failed", "disabled"]
# What the token endpoint answers (RFC 6749, section 5.2: status 400 or 401 with this
# "error" code) when it refuses the stored credentials themselves: the refresh token
# expired or was revoked, or the OAuth client is unknown or may not use it. Nothing
# about any one booking, and no retry helps until someone reconnects the account.
# Every other failure of a refresh (network, timeout, 5xx, rate limit, an answer that
# cannot be read) is an ordinary failure that a retry may fix.
CREDENTIAL_REJECTIONS = frozenset({"invalid_grant", "invalid_client", "unauthorized_client"})
# Google's reasons for a 403 that a later retry can fix.
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"})

# Through uvicorn's logger, like app.mail: under uvicorn only its loggers have a handler.
logger = logging.getLogger("uvicorn.error")
# Google's error reasons ("invalid_grant", "duplicate", "rateLimitExceeded" ...). Anything
# else in a reply is never logged.
_REASON = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


class CalendarError(Exception):
    """A sync step failed. The message is safe to log: no token, no event content.

    permanent: retrying the same call cannot fix it (the event id belongs to another
    booking, the event was deleted by hand, a request Google refuses as invalid).
    Everything else (network, timeouts, 5xx, rate limits, an expired or revoked
    refresh token that someone may reconnect) is worth retrying.

    credentials: Google refused the stored credentials when asked for an access token
    (CREDENTIAL_REJECTIONS). Never permanent: it says nothing about this booking, and
    it ends when the account is reconnected.
    """

    def __init__(
        self,
        message: str,
        *,
        permanent: bool = False,
        unknown: bool = False,
        credentials: bool = False,
    ) -> None:
        super().__init__(message)
        self.permanent = permanent
        self.unknown = unknown
        self.credentials = credentials


class SentButUnanswered(http.client.HTTPException):
    """The request may have reached Google, but no answer came back (a read timeout, a
    reset while waiting). Unlike a failure to connect (DNS, refused, TLS handshake), it
    proves nothing: Google may still be working on it, or have done it and lost the
    reply. An HTTPException, so every caller that retries network errors still does.
    """


@dataclass(frozen=True)
class Outcome:
    """One attempt's result. reason is short and safe to store and log."""

    ok: bool
    permanent: bool = False
    reason: str | None = None
    # A create that may still take effect later (F3): app.calendar_sync then checks,
    # for a while after any deletion, that no event appeared after all.
    unknown: bool = False
    # Google refused the shared credentials (CalendarError.credentials): the call was
    # never made. app.calendar_sync keeps the row pending without counting an attempt.
    credentials: bool = False


def _permanent(status: int, reason: str) -> bool:
    """Whether Google's answer means retrying the same call is pointless."""
    if status >= 500 or status in (401, 408, 429):
        return False
    if status == 403 and reason in RATE_LIMIT_REASONS:
        return False
    return 400 <= status < 500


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
        # Connecting first: a failure here (DNS, refused, TLS handshake) means not one
        # byte of the request was sent, so Google cannot act on it.
        connection.connect()
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read(REPLY_MAX_BYTES)
        except (OSError, http.client.HTTPException) as error:
            raise SentButUnanswered(type(error).__name__) from error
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


# What a presence check (F2) found for a booking whose event should exist:
# present: the event is there and live. deleted: it was deleted (still readable with
# status "cancelled", or gone from a calendar that is itself readable). foreign: the id
# belongs to an event that is not this booking's. None (from check_event): could not
# tell (network, Google error); nothing is concluded.
Presence = Literal["present", "deleted", "foreign"]


class CalendarSync(Protocol):
    enabled: bool

    async def ensure_event(self, details: EventDetails) -> Outcome: ...

    async def remove_event(self, booking_id: uuid.UUID) -> Outcome: ...

    async def check_event(self, booking_id: uuid.UUID) -> Presence | None: ...


class CalendarSyncOff:
    """Sync is off (GOOGLE_* unset): nothing is sent anywhere, and the API says so."""

    enabled = False

    async def ensure_event(self, details: EventDetails) -> Outcome:
        return Outcome(ok=False, permanent=True, reason="disabled")

    async def remove_event(self, booking_id: uuid.UUID) -> Outcome:
        return Outcome(ok=False, permanent=True, reason="disabled")

    async def check_event(self, booking_id: uuid.UUID) -> Presence | None:
        return None


class _TokenCache:
    """Access tokens per (client file, refresh token), in memory, shared by all threads.

    Keyed by a hash, so the refresh token itself is not kept here. A token is used only
    until TOKEN_EXPIRY_MARGIN_SECONDS before Google's expires_in runs out.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[str, tuple[str, float]] = {}
        # One refresh at a time per key (GoogleCalendarSync._access_token). Separate
        # from _lock, which is never held while waiting for one of these.
        self._refreshing: dict[str, threading.Lock] = {}

    def refresh_lock(self, key: str) -> threading.Lock:
        with self._lock:
            return self._refreshing.setdefault(key, threading.Lock())

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._tokens.get(key)
            if entry is None or entry[1] <= time.monotonic():
                self._tokens.pop(key, None)
                return None
            return entry[0]

    def put(self, key: str, token: str, expires_in: float) -> None:
        with self._lock:
            expires = time.monotonic() + expires_in - TOKEN_EXPIRY_MARGIN_SECONDS
            self._tokens[key] = (token, expires)

    def drop(self, key: str, token: str | None = None) -> None:
        """Forget the cached token; given `token`, only while it is still that one, so a
        401 for an old token does not throw away the new one another thread just got."""
        with self._lock:
            entry = self._tokens.get(key)
            if entry is not None and (token is None or entry[0] == token):
                del self._tokens[key]

    def clear(self) -> None:
        with self._lock:
            self._tokens.clear()


TOKEN_CACHE = _TokenCache()


class GoogleCalendarSync:
    """The Google Calendar API. Never raises: every failure becomes an Outcome, logged."""

    enabled = True

    def __init__(self, settings: Settings) -> None:
        # Built only when all three settings are set (get_calendar_sync).
        calendar = quote(settings.google_calendar_id or "", safe="")
        self._events_path = f"/calendar/v3/calendars/{calendar}/events"
        self._client_file = settings.google_oauth_client_file
        self._refresh_token = settings.google_oauth_refresh_token
        self._timezone = settings.office_timezone
        self._restore_deleted = settings.google_calendar_restore_deleted

    async def ensure_event(self, details: EventDetails) -> Outcome:
        return await self._run("create", details.booking_id, self._ensure, details)

    async def remove_event(self, booking_id: uuid.UUID) -> Outcome:
        return await self._run("delete", booking_id, self._remove, booking_id)

    async def check_event(self, booking_id: uuid.UUID) -> Presence | None:
        """Is this booking's event still there (F2)? None when that cannot be told."""
        try:
            return await asyncio.to_thread(self._check, booking_id)
        except CalendarError as error:
            logger.warning("Google Calendar check failed for booking %s: %s", booking_id, error)
        except (OSError, http.client.HTTPException) as error:
            logger.warning(
                "Google Calendar check failed for booking %s: %s", booking_id, type(error).__name__
            )
        return None

    async def _run[T](
        self, action: str, booking_id: uuid.UUID, step: Callable[[T], None], argument: T
    ) -> Outcome:
        try:
            await asyncio.to_thread(step, argument)
        except CalendarError as error:
            logger.warning(
                "Google Calendar %s failed for booking %s: %s", action, booking_id, error
            )
            return Outcome(
                ok=False,
                permanent=error.permanent,
                reason=str(error)[:300],
                unknown=error.unknown and action == "create",
                credentials=error.credentials,
            )
        except SentButUnanswered as error:  # before OSError: it is not proof of anything
            logger.warning(
                "Google Calendar %s got no answer for booking %s: %s", action, booking_id, error
            )
            return Outcome(ok=False, reason=f"no answer ({error})", unknown=action == "create")
        except (OSError, http.client.HTTPException) as error:  # timeout, TLS, DNS, refused
            logger.warning(
                "Google Calendar %s failed for booking %s: %s",
                action,
                booking_id,
                type(error).__name__,
            )
            return Outcome(ok=False, reason=type(error).__name__)
        logger.info("Google Calendar %s done for booking %s", action, booking_id)
        return Outcome(ok=True)

    def _cache_key(self) -> str:
        secret = self._refresh_token.get_secret_value() if self._refresh_token else ""
        material = f"{self._client_file}\0{secret}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _access_token(self) -> str:
        if self._client_file is None or self._refresh_token is None:
            raise CalendarError("Google Calendar sync is not configured")
        key = self._cache_key()
        cached = TOKEN_CACHE.get(key)
        if cached is not None:
            return cached
        # One refresh at a time in this process: threads that waited then find the new
        # token cached. The wait is bounded, and the lock is released however the
        # refresh ends, so a failed refresh only makes the next caller try again.
        lock = TOKEN_CACHE.refresh_lock(key)
        if not lock.acquire(timeout=REFRESH_WAIT_SECONDS):
            raise CalendarError("timed out waiting for another access token refresh")
        try:
            cached = TOKEN_CACHE.get(key)
            if cached is not None:
                return cached
            return self._refresh(key)
        finally:
            lock.release()

    def _refresh(self, key: str) -> str:
        """A new access token from the refresh token (caller holds the refresh lock)."""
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
            raise CalendarError(
                f"token refresh answered {status} {reason}{hint}",
                credentials=status in (400, 401) and reason in CREDENTIAL_REJECTIONS,
            )
        answer = _json_object(reply)
        token = answer.get("access_token")
        if not (isinstance(token, str) and token):
            raise CalendarError("token refresh answered without an access token")
        expires_in = answer.get("expires_in")
        if isinstance(expires_in, int | float) and expires_in > TOKEN_EXPIRY_MARGIN_SECONDS:
            TOKEN_CACHE.put(key, token, float(expires_in))
        return token

    def _call(
        self, method: str, path: str, body: dict[str, object] | None = None
    ) -> tuple[int, bytes]:
        """One API call. A 401 (the cached token was revoked, or expired early) drops the
        cached token and tries once more with a new one."""
        data = None if body is None else json.dumps(body).encode("utf-8")
        status, reply = 0, b""
        for _ in range(2):
            token = self._access_token()
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            }
            if data is not None:
                headers["Content-Type"] = "application/json"
            status, reply = _https(API_HOST, method, path, body=data, headers=headers)
            if status != 401:
                break
            TOKEN_CACHE.drop(self._cache_key(), token)
        return status, reply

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
        status, reply = self._call("POST", self._events_path, self._event(details))
        if 200 <= status < 300:
            return
        if status != 409:
            reason = _reason(reply)
            raise CalendarError(
                f"creating the event answered {status} {reason}",
                permanent=_permanent(status, reason),
                # A server error does not prove the insert was not committed.
                unknown=status >= 500,
            )
        # 409: an event with this id exists. Done only if it is this booking's, and live
        # (best effort: Google may not detect every id collision at creation time).
        status, reply = self._call("GET", f"{self._events_path}/{event_id(details.booking_id)}")
        if status != 200:
            raise CalendarError(f"the event id is taken, and reading it answered {status}")
        existing = _json_object(reply)
        if _private_booking_id(existing) != str(details.booking_id):
            raise CalendarError(
                "the event id is taken by an event that is not this booking's", permanent=True
            )
        if existing.get("status") == "cancelled":
            # Deleted by hand in Google (F2): restored under the same id, or reported.
            self._restore(details)

    def _restore(self, details: EventDetails) -> None:
        """Bring this booking's deleted event back, under its own id (F2).

        Only when the setting is on and the booking has not ended. The caller holds the
        row's lease at the claimed revision, so a cancellation meanwhile supersedes this
        attempt and its deletion runs after it (app.calendar_sync). An update is
        idempotent: repeating it after a lost answer changes nothing more.
        """
        if not self._restore_deleted:
            raise CalendarError(
                "this booking's event was deleted in Google Calendar", permanent=True
            )
        if details.end_at <= datetime.now(UTC):
            raise CalendarError(
                "this booking's event was deleted in Google Calendar, and the booking has "
                "ended: not restored",
                permanent=True,
            )
        path = f"{self._events_path}/{event_id(details.booking_id)}"
        status, reply = self._call("PUT", path, {**self._event(details), "status": "confirmed"})
        if status != 200:
            reason = _reason(reply)
            raise CalendarError(
                f"restoring the deleted event answered {status} {reason}",
                permanent=_permanent(status, reason),
            )
        restored = _json_object(reply)
        if restored.get("status") == "cancelled" or _private_booking_id(restored) != str(
            details.booking_id
        ):
            raise CalendarError("restoring the deleted event did not bring it back")
        logger.info("Google Calendar event restored for booking %s", details.booking_id)

    def _check(self, booking_id: uuid.UUID) -> Presence:
        status, reply = self._call("GET", f"{self._events_path}/{event_id(booking_id)}")
        if status == 200:
            event = _json_object(reply)
            if _private_booking_id(event) != str(booking_id):
                return "foreign"
            return "deleted" if event.get("status") == "cancelled" else "present"
        if status in (404, 410):
            # As for a deletion: only a readable calendar means "no such event".
            check, _ = self._call("GET", f"{self._events_path}?maxResults=1")
            if check == 200:
                return "deleted"
            raise CalendarError(f"the calendar cannot be read (answered {check})")
        raise CalendarError(f"reading the event answered {status} {_reason(reply)}")

    def _remove(self, booking_id: uuid.UUID) -> None:
        status, reply = self._call("DELETE", f"{self._events_path}/{event_id(booking_id)}")
        # 410: already deleted. Either way the event is gone.
        if 200 <= status < 300 or status == 410:
            return
        if status == 404:
            # Never created (its create failed), or the calendar itself is not reachable:
            # Google answers 404 for both. Only a readable calendar means "no event".
            check, _ = self._call("GET", f"{self._events_path}?maxResults=1")
            if check == 200:
                return
            raise CalendarError(f"the calendar cannot be read (answered {check})")
        reason = _reason(reply)
        raise CalendarError(
            f"deleting the event answered {status} {reason}", permanent=_permanent(status, reason)
        )


def get_calendar_sync(settings: AppSettings) -> CalendarSync:
    if settings.google_calendar_enabled:
        return GoogleCalendarSync(settings)
    return CalendarSyncOff()


AppCalendarSync = Annotated[CalendarSync, Depends(get_calendar_sync)]
