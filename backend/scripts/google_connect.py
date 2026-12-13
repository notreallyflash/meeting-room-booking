"""Connect Google Calendar sync (design G1.5): sign in once and save the refresh token.

Run in your own PowerShell window, from backend/, with the development dependencies
installed (pip install -c constraints.txt -e ".[dev]"):

    .venv\\Scripts\\python scripts\\google_connect.py --account <central account email>
        --calendar-id <the dedicated calendar's ID> [--client-file <path>]

Without --client-file, the path of the Desktop OAuth client JSON is asked for. The
file is read, never printed, and must be outside the repository.

What it does, in order (nothing is saved unless every step passes)
1. Preflight, no network: the repository's .env exists, is a regular file, is not
   tracked by Git and is ignored by Git, and so is a .env.*.tmp path next to it (the
   kind of temporary file step 4 writes); the app's current settings load; the office
   time zone is Asia/Kuwait; no GOOGLE_* variable is set in the environment (it would
   override .env); the client file is a "Desktop app" client whose endpoints are
   Google's own.
2. Sign-in with Google's InstalledAppFlow (google-auth-oauthlib): PKCE S256, offline
   access, a consent prompt (so Google issues a refresh token), the account pre-selected
   with login_hint, and exactly one scope, calendar.events.owned. The callback listener
   is this script's own (not the library's one-shot run_local_server): it listens on
   127.0.0.1 only, on a port the OS assigns, for at most 15 minutes, and keeps
   listening until Google's reply arrives. A connection that sends no complete request
   within CALLBACK_CONNECTION_TIMEOUT_SECONDS (an empty, speculative or partial one) is
   dropped, and any other request is answered and ignored; neither ends the wait. The
   reply's state is compared with this sign-in's (constant time) and checked again by
   oauthlib in the code exchange, which also sends the PKCE verifier. A denied consent,
   a wrong state or a reduced scope stops here. The sign-in address, the reply's query
   string, the state and the code are never printed or logged.
3. Checks with the new credentials: Google granted calendar.events.owned and a refresh
   token; you confirm at a prompt that the account you chose in the browser is
   --account; the refresh token works; the dedicated calendar is readable, its title is
   exactly "Meeting Room Bookings", and the signed-in account has owner-level access to
   it. Only that calendar's metadata is requested (fields=summary,accessRole,timeZone),
   never an event.
4. .env is updated atomically: a temporary file next to it (itself ignored by Git)
   gets the original bytes with only GOOGLE_CALENDAR_ID, GOOGLE_OAUTH_CLIENT_FILE and
   GOOGLE_OAUTH_REFRESH_TOKEN set (replaced in place, or appended). It is checked
   (every other setting parses to the same value, the three new ones exactly, and the
   app accepts the result) and only then moved over .env. If .env changed meanwhile,
   nothing is written.

What is confirmed, and what is not verified
* The account is confirmed by you, not verified by the script. With
  calendar.events.owned as the only scope, Google does not tell the script which
  account signed in, and the script asks for no identity scope (openid, email).
  login_hint pre-selects --account; after the consent screen the script asks you to
  confirm the account you chose, and anything but "yes" stops it with nothing written.
  This is a manual confirmation, not a cryptographic identity check.
* accessRole "owner" is the signed-in account's access level on the calendar. It does
  not prove who created the calendar or who owns its data.

Secrets
* The client secret, the authorization code, the PKCE verifier and the access and
  refresh tokens are never printed or logged: the libraries' loggers that would log
  them (callback request line, token request bodies) are held at WARNING, and errors
  are reported by type or by Google's short error code only, never with a traceback.
* The refresh token is written only to .env. No token.json or other token file is made.
* Requests ignore proxy and CA-bundle environment variables and never follow redirects.

Exit status: 0 success, 1 not started, 2 stopped by a check, 3 error, 130 interrupted.
"""

import argparse
import hmac
import io
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
import wsgiref.simple_server
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from urllib.parse import parse_qs, quote

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import google.auth.exceptions  # noqa: E402
import google.auth.transport.requests  # noqa: E402
import requests  # noqa: E402
from dotenv import dotenv_values  # noqa: E402
from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: E402
from oauthlib.oauth2.rfc6749.errors import (  # noqa: E402
    AccessDeniedError,
    MismatchingStateError,
    OAuth2Error,
)
from pydantic import ValidationError  # noqa: E402

from app.config import ROOT_DIR, Settings, _is_inside  # noqa: E402
from app.google_calendar import SCOPE, CalendarError, _reason, load_oauth_client  # noqa: E402

OFFICE_TIMEZONE = "Asia/Kuwait"
# The only endpoints a client file may name: Google's own, over HTTPS.
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
CALENDAR_SUMMARY = "Meeting Room Bookings"  # the dedicated calendar's exact title
SIGN_IN_TIMEOUT_SECONDS = 900
# A callback connection that has not sent a complete request by then is dropped, so an
# empty or speculative connection cannot hold the listener.
CALLBACK_CONNECTION_TIMEOUT_SECONDS = 5
SIGN_IN_SUCCESS_MESSAGE = (
    "Meeting Room Booking: the Google sign-in is finished. "
    "You can close this tab and return to the terminal."
)
HTTP_TIMEOUT_SECONDS = 15
ENV_KEYS = ("GOOGLE_CALENDAR_ID", "GOOGLE_OAUTH_CLIENT_FILE", "GOOGLE_OAUTH_REFRESH_TOKEN")
ENV_HEADER = "# Google Calendar sync (demo; written by backend/scripts/google_connect.py)"
# Shaped like the temporary file write_env_atomically makes (mkstemp ".env." + ".tmp"),
# so the preflight proves such a file is ignored before any sign-in.
ENV_TEMP_EXAMPLE = ".env.xxxxxxxx.tmp"
# Loggers that would otherwise record secrets: the callback request line (with the
# authorization code), token request and response bodies, the PKCE verifier.
NOISY_LOGGERS = ("google_auth_oauthlib", "requests_oauthlib", "oauthlib", "urllib3", "google")

EXIT_OK, EXIT_NOT_STARTED, EXIT_STOPPED, EXIT_ERROR, EXIT_INTERRUPTED = 0, 1, 2, 3, 130

_ACCOUNT = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CALENDAR_ID = re.compile(r"[a-z0-9._-]{1,200}@group\.calendar\.google\.com")
_REFRESH_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{10,2048}")
_GIT_ERROR = "Git could not answer, so it is not proven that .env stays out of Git"


class Stop(Exception):
    """A check failed. The message is safe to print: no secret, no file content."""

    def __init__(self, message: str, code: int = EXIT_STOPPED) -> None:
        super().__init__(message)
        self.code = code


def say(message: str) -> None:
    print(message, flush=True)


def quiet_libraries() -> None:
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def isolate_environment(environ: dict[str, str]) -> None:
    """oauthlib's checks stay strict, and .env is what the app will read."""
    environ.pop("OAUTHLIB_RELAX_TOKEN_SCOPE", None)
    environ.pop("OAUTHLIB_INSECURE_TRANSPORT", None)
    overriding = [key for key in ENV_KEYS if key in environ]
    if overriding:
        raise Stop(
            f"{', '.join(overriding)} is set in this shell's environment and would override "
            ".env; remove it and run again",
            EXIT_NOT_STARTED,
        )


# --- Arguments --------------------------------------------------------------------------


def checked_account(value: str) -> str:
    value = value.strip()
    if not _ACCOUNT.fullmatch(value):
        raise Stop("--account must be an email address", EXIT_NOT_STARTED)
    return value


def checked_calendar_id(value: str) -> str:
    value = value.strip()
    if not _CALENDAR_ID.fullmatch(value):
        raise Stop(
            "--calendar-id must be a dedicated calendar's ID (...@group.calendar.google.com)",
            EXIT_NOT_STARTED,
        )
    return value


# --- .env and Git -----------------------------------------------------------------------


def _git(root: Path, *args: str) -> int:
    git = shutil.which("git")
    if git is None:
        raise Stop(f"{_GIT_ERROR} (git was not found)", EXIT_NOT_STARTED)
    try:
        result = subprocess.run(
            [git, "-C", str(root), *args],
            capture_output=True,
            timeout=30,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise Stop(_GIT_ERROR, EXIT_NOT_STARTED) from None
    return result.returncode


def check_git_ignores(root: Path, path: Path) -> None:
    """The exact file is not tracked, and Git ignores it."""
    relative = path.relative_to(root).as_posix()
    if _git(root, "ls-files", "--error-unmatch", "--", relative) == 0:
        raise Stop(f"{relative} is tracked by Git")
    status = _git(root, "check-ignore", "-q", "--", relative)
    if status == 1:
        raise Stop(f"Git does not ignore {relative}")
    if status != 0:
        raise Stop(_GIT_ERROR)


def env_target(root: Path) -> Path:
    path = root / ".env"
    if path.is_symlink() or not path.is_file():
        raise Stop(f"{path} must be an existing regular file", EXIT_NOT_STARTED)
    return path


def parse_env(data: bytes) -> dict[str, str | None]:
    """The values the app will read (python-dotenv, as pydantic-settings uses it)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Stop(".env is not UTF-8 text", EXIT_NOT_STARTED) from None
    return dict(dotenv_values(stream=io.StringIO(text)))


def _env_line_key(line: str) -> str | None:
    match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
    return match.group(1) if match else None


def env_values(calendar_id: str, client_file: Path, refresh_token: str) -> dict[str, str]:
    """The three lines' values, in a form python-dotenv reads back exactly."""
    path = client_file.as_posix()
    if any(char in path for char in "'\\\"") or any(ord(char) < 32 for char in path):
        raise Stop("The client file's path must not contain quotes, backslashes or controls")
    if not _REFRESH_TOKEN.fullmatch(refresh_token):
        raise Stop("Google returned a refresh token in an unexpected form")
    return {
        "GOOGLE_CALENDAR_ID": calendar_id,
        "GOOGLE_OAUTH_CLIENT_FILE": f"'{path}'",
        "GOOGLE_OAUTH_REFRESH_TOKEN": refresh_token,
    }


def updated_env(text: str, values: Mapping[str, str]) -> str:
    """The original text with only the given keys set: replaced in place, else appended."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    seen: set[str] = set()
    for index, line in enumerate(lines):
        key = _env_line_key(line)
        if key in values:
            if key in seen:
                raise Stop(f".env sets {key} more than once; fix it by hand first")
            seen.add(key)
            ending = line[len(line.rstrip("\r\n")) :] or newline
            lines[index] = f"{key}={values[key]}{ending}"
    missing = [key for key in values if key not in seen]
    if missing:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        block = [newline] if lines else []
        block.append(ENV_HEADER + newline)
        block.extend(f"{key}={values[key]}{newline}" for key in missing)
        lines.extend(block)
    return "".join(lines)


def check_env_round_trip(
    before: Mapping[str, str | None], after: Mapping[str, str | None], expected: Mapping[str, str]
) -> None:
    """Every other setting reads back unchanged; the new ones read back exactly."""
    for key in set(before) | set(after):
        if key in expected:
            continue
        if before.get(key) != after.get(key) or (key in before) != (key in after):
            raise Stop(f"Updating .env would change {key}")
    for key, value in expected.items():
        if after.get(key) != value:
            raise Stop(f"{key} would not read back as written")


def check_app_settings(env_file: Path) -> Settings:
    """The app's own settings load from env_file (validation errors by field, no values)."""
    try:
        return Settings(_env_file=env_file)
    except ValidationError as error:
        fields = sorted(
            {".".join(str(part) for part in item["loc"]) or "settings" for item in error.errors()}
        )
        raise Stop(f"The app's settings do not load: check {', '.join(fields)}") from None


def write_env_atomically(
    target: Path,
    original: bytes,
    new_text: str,
    *,
    check_ignored: Callable[[Path], None],
    check_candidate: Callable[[Path], None],
) -> None:
    """Replace target with new_text in one step, or leave it exactly as it was."""
    check_ignored(target)  # again, right before writing
    if target.read_bytes() != original:
        raise Stop(".env changed while this script was running")
    descriptor, name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=target.parent)
    candidate = Path(name)
    try:
        os.close(descriptor)
        check_ignored(candidate)  # before any secret is written into it
        with candidate.open("wb") as file:
            file.write(new_text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
        check_candidate(candidate)
        if target.read_bytes() != original:
            raise Stop(".env changed while this script was running")
        os.replace(candidate, target)
    finally:
        candidate.unlink(missing_ok=True)


# --- The OAuth client file --------------------------------------------------------------


def load_client_config(path: Path) -> dict[str, dict[str, str]]:
    """The Desktop client's id, secret and Google endpoints. Never prints the file."""
    if path.is_symlink() or not path.is_file():
        raise Stop("The client file must be an existing regular file", EXIT_NOT_STARTED)
    if _is_inside(path, ROOT_DIR):
        raise Stop("The client file must be outside the repository", EXIT_NOT_STARTED)
    try:
        client = load_oauth_client(path)  # the same check the app makes at start-up
        data = json.loads(path.read_text(encoding="utf-8"))
    except CalendarError as error:
        raise Stop(str(error), EXIT_NOT_STARTED) from None
    except (OSError, UnicodeDecodeError, ValueError):
        raise Stop("The client file cannot be read as JSON", EXIT_NOT_STARTED) from None
    installed = data["installed"]
    if installed.get("auth_uri") != AUTH_URI or installed.get("token_uri") != TOKEN_URI:
        raise Stop("The client file names endpoints that are not Google's", EXIT_NOT_STARTED)
    return {
        "installed": {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "auth_uri": AUTH_URI,
            "token_uri": TOKEN_URI,
        }
    }


def ask_client_file(input_fn: Callable[[str], str]) -> Path:
    answer = input_fn("Path of the Desktop OAuth client JSON (outside the repository): ")
    return Path(answer.strip().strip('"').strip())


# --- Sign-in ----------------------------------------------------------------------------


def build_flow(client_config: Mapping[str, object]) -> InstalledAppFlow:
    flow = InstalledAppFlow.from_client_config(
        dict(client_config), scopes=[SCOPE], autogenerate_code_verifier=True
    )
    flow.oauth2session.trust_env = False  # no proxy or CA bundle from the environment
    return flow


class CallbackServer(wsgiref.simple_server.WSGIServer):
    """The loopback listener for Google's reply: one connection at a time, many in turn.

    The port is held exclusively on Windows (as google-auth-oauthlib does), so no other
    program can bind it meanwhile. A connection that fails (no complete request in time,
    reset, broken) is dropped quietly: never printed, never logged.
    """

    allow_reuse_address = False

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.connections = 0
        super().__init__(*args, **kwargs)

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def verify_request(self, request: object, client_address: object) -> bool:
        self.connections += 1
        return True

    def handle_error(self, request: object, client_address: object) -> None:
        pass  # no traceback: it could quote the request


class CallbackHandler(wsgiref.simple_server.WSGIRequestHandler):
    """One HTTP request per connection, with a deadline for receiving it."""

    timeout = CALLBACK_CONNECTION_TIMEOUT_SECONDS  # applied to the connection's socket

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass  # the request line holds the authorization code and the state


class CallbackApp:
    """Answers each request; remembers only the reply to this sign-in (or a forged one)."""

    def __init__(self) -> None:
        self.expected_state: str | None = None
        self.query: str | None = None  # Google's reply: code (or error) and this state
        self.mismatch = False  # a reply carrying a state that is not this sign-in's
        self.requests = 0  # complete requests received
        self.ignored = 0  # of those, requests that were not a sign-in reply at all

    def __call__(self, environ: dict[str, str], start_response: Callable) -> Iterable[bytes]:
        def answer(status: str, text: str) -> list[bytes]:
            start_response(status, [("Content-Type", "text/plain; charset=utf-8")])
            return [text.encode("utf-8")]

        self.requests += 1
        if self.query is not None or self.mismatch:
            return answer("410 Gone", "This sign-in has already ended. Return to the terminal.")
        query = environ.get("QUERY_STRING", "")
        fields = parse_qs(query, keep_blank_values=True)
        is_reply = "code" in fields or "error" in fields
        at_root = environ.get("REQUEST_METHOD") == "GET" and environ.get("PATH_INFO") == "/"
        if not (at_root and is_reply):
            self.ignored += 1  # a favicon, a probe, a bare visit: answered, the wait goes on
            return answer("404 Not Found", "This address only receives the Google sign-in reply.")
        states = fields.get("state", [])
        expected = self.expected_state or ""
        if not (
            expected
            and len(states) == 1
            and hmac.compare_digest(states[0].encode("utf-8"), expected.encode("utf-8"))
        ):
            self.mismatch = True
            return answer("400 Bad Request", "This reply does not belong to this sign-in.")
        self.query = query
        return answer("200 OK", SIGN_IN_SUCCESS_MESSAGE)


def wait_for_reply(server: CallbackServer, app: CallbackApp, timeout_seconds: float) -> str:
    """Handle connections one after another until this sign-in's reply arrives.

    Returns the reply's query string. Stops on a forged state, or when the time is up.
    """
    deadline = time.monotonic() + timeout_seconds
    while app.query is None and not app.mismatch:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Stop(
                f"No sign-in arrived within {timeout_seconds:g} seconds (connections to the "
                f"listener: {server.connections}, without a complete request: "
                f"{server.connections - app.requests}, other requests ignored: {app.ignored})"
            )
        server.timeout = remaining
        server.handle_request()  # one connection, or returns when the time is up
    if app.mismatch:
        raise Stop("The sign-in reply did not belong to this sign-in (state mismatch)")
    return app.query or ""


def sign_in(
    flow: InstalledAppFlow,
    account: str,
    *,
    open_browser: bool = True,
    timeout_seconds: float | None = None,
):
    """Google's consent screen, then the code exchange; returns the credentials."""
    if timeout_seconds is None:
        timeout_seconds = SIGN_IN_TIMEOUT_SECONDS
    app = CallbackApp()
    server = wsgiref.simple_server.make_server(
        "127.0.0.1", 0, app, server_class=CallbackServer, handler_class=CallbackHandler
    )  # loopback only; port 0: the OS assigns a free port
    try:
        flow.redirect_uri = f"http://127.0.0.1:{server.server_port}/"
        # The flow adds the PKCE challenge (S256) and a fresh state.
        url, app.expected_state = flow.authorization_url(
            access_type="offline", prompt="consent", login_hint=account
        )
        if not open_browser:
            raise Stop("This script signs in through your default browser only")
        if not webbrowser.get().open(url, new=1, autoraise=True):
            raise Stop("No browser could be opened for the Google sign-in")
        minutes = timeout_seconds / 60
        say(f"  Waiting up to {minutes:g} minutes for Google to return to this computer.")
        query = wait_for_reply(server, app, timeout_seconds)
        # oauthlib checks the state again and sends the PKCE verifier with the code. It
        # insists on https for the reply's address; only the query is read from it.
        flow.fetch_token(authorization_response=f"https://127.0.0.1:{server.server_port}/?{query}")
        return flow.credentials
    except MismatchingStateError:
        raise Stop("The sign-in reply did not belong to this sign-in (state mismatch)") from None
    except AccessDeniedError:
        raise Stop("Access was denied on Google's consent screen") from None
    except OAuth2Error as error:
        code = error.error if re.fullmatch(r"[a-z_]{1,64}", str(error.error)) else "unknown"
        raise Stop(f"Google refused the sign-in ({code})") from None
    except Warning:  # oauthlib: the granted scope differs from the requested one
        raise Stop(
            "Google did not grant the Calendar permission (calendar.events.owned); "
            "tick it on the consent screen"
        ) from None
    except requests.RequestException as error:
        raise Stop(f"The code exchange with Google failed ({type(error).__name__})") from None
    finally:
        server.server_close()


def check_granted(credentials: object) -> None:
    """A refresh token, and the Calendar permission among the granted scopes."""
    granted = getattr(credentials, "granted_scopes", None)
    scopes = set(granted.split() if isinstance(granted, str) else granted or ())
    if SCOPE not in scopes:
        raise Stop("Google did not grant the Calendar permission (calendar.events.owned)")
    token = getattr(credentials, "refresh_token", None)
    if not (isinstance(token, str) and token):
        raise Stop(
            "Google returned no refresh token; remove this app's access at "
            "https://myaccount.google.com/permissions and run again"
        )


def confirm_account(account: str, input_fn: Callable[[str], str]) -> None:
    """You confirm the account: with this one scope the script cannot see its email."""
    say("  Which account you chose in the browser is not visible to this script.")
    try:
        answer = input_fn(f"  Type yes if you chose {account} (anything else stops): ")
    except EOFError:
        answer = ""
    if answer.strip().casefold() != "yes":
        raise Stop(f"You did not confirm that the account chosen in the browser is {account}")


# --- Checks with the new credentials ----------------------------------------------------


def calendar_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    return session


def refresh_access(credentials, session: requests.Session) -> None:
    """The refresh token works with this client: exactly what the app will rely on."""
    try:
        credentials.refresh(google.auth.transport.requests.Request(session))
    except google.auth.exceptions.RefreshError:
        raise Stop("The new refresh token was refused by Google") from None
    except (google.auth.exceptions.TransportError, requests.RequestException) as error:
        raise Stop(f"Google could not be reached ({type(error).__name__})") from None


def calendar_metadata(
    session: requests.Session, access_token: str, calendar_id: str, what: str
) -> dict[str, object]:
    """summary, accessRole and timeZone of a calendar; no event is ever fetched."""
    try:
        response = session.get(
            f"{CALENDAR_API}/calendars/{quote(calendar_id, safe='')}/events",
            params={"maxResults": "1", "fields": "summary,accessRole,timeZone"},
            headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            timeout=HTTP_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
    except requests.RequestException as error:
        raise Stop(f"Google Calendar could not be reached ({type(error).__name__})") from None
    if response.status_code != 200:
        raise Stop(
            f"{what} cannot be read (Google answered {response.status_code} "
            f"{_reason(response.content)})"
        )
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise Stop(f"{what}: Google's answer was not JSON")
    return body


def check_calendar(credentials, session: requests.Session, calendar_id: str):
    """Readable, titled exactly CALENDAR_SUMMARY, and owner-level access for this sign-in.

    accessRole is the signed-in account's access level, not proof of who created the
    calendar. Returns the calendar's own time zone.
    """
    calendar = calendar_metadata(session, credentials.token, calendar_id, "The dedicated calendar")
    if calendar.get("summary") != CALENDAR_SUMMARY:
        raise Stop(f'The dedicated calendar\'s title is not exactly "{CALENDAR_SUMMARY}"')
    if calendar.get("accessRole") != "owner":
        raise Stop("The signed-in account has no owner-level access to the dedicated calendar")
    return calendar.get("timeZone")


# --- Main -------------------------------------------------------------------------------


def run(
    args: argparse.Namespace,
    *,
    root: Path,
    environ: dict[str, str],
    input_fn: Callable[[str], str],
    open_browser: bool,
) -> int:
    quiet_libraries()
    isolate_environment(environ)
    account = checked_account(args.account)
    calendar_id = checked_calendar_id(args.calendar_id)

    say("Preflight (nothing is sent anywhere yet)")
    target = env_target(root)
    check_git_ignores(root, target)
    check_git_ignores(root, target.with_name(ENV_TEMP_EXAMPLE))  # before any browser opens
    original = target.read_bytes()
    before = parse_env(original)
    current = check_app_settings(target)
    if current.office_timezone != OFFICE_TIMEZONE:
        raise Stop(f"OFFICE_TIMEZONE must be {OFFICE_TIMEZONE}", EXIT_NOT_STARTED)
    client_file = (args.client_file or ask_client_file(input_fn)).expanduser()
    client_config = load_client_config(client_file)
    client_file = client_file.resolve()
    say("  .env and .env.*.tmp are ignored by Git, the settings load, the client file is")
    say("  a Desktop client.")

    say("Signing in with Google (a browser window opens)")
    credentials = sign_in(build_flow(client_config), account, open_browser=open_browser)
    check_granted(credentials)
    say("  Signed in; Google granted calendar.events.owned and a refresh token.")
    confirm_account(account, input_fn)
    say(f"  Account confirmed by you as {account} (the script cannot verify it).")

    say("Checking the dedicated calendar")
    session = calendar_session()
    refresh_access(credentials, session)
    calendar_timezone = check_calendar(credentials, session, calendar_id)
    say(f'  "{CALENDAR_SUMMARY}" is readable and this sign-in has owner-level access to it;')
    say("  the refresh token works.")
    if calendar_timezone != OFFICE_TIMEZONE:
        say(
            f"  Note: the calendar's own time zone is {calendar_timezone}; events are still "
            f"written in {OFFICE_TIMEZONE}."
        )

    say("Saving the three GOOGLE_* settings in .env")
    values = env_values(calendar_id, client_file, credentials.refresh_token)
    expected = {
        "GOOGLE_CALENDAR_ID": calendar_id,
        "GOOGLE_OAUTH_CLIENT_FILE": client_file.as_posix(),
        "GOOGLE_OAUTH_REFRESH_TOKEN": credentials.refresh_token,
    }
    new_text = updated_env(original.decode("utf-8"), values)

    def check_candidate(candidate: Path) -> None:
        check_env_round_trip(before, parse_env(candidate.read_bytes()), expected)
        settings = check_app_settings(candidate)
        if not settings.google_calendar_enabled:
            raise Stop("The app would not turn Google Calendar sync on")

    write_env_atomically(
        target,
        original,
        new_text,
        check_ignored=lambda candidate: check_git_ignores(root, candidate),
        check_candidate=check_candidate,
    )
    say("Done: .env holds GOOGLE_CALENDAR_ID, GOOGLE_OAUTH_CLIENT_FILE and")
    say("GOOGLE_OAUTH_REFRESH_TOKEN. Restart the API; its log says 'Google Calendar sync: on'.")
    say("While the Google app is in Testing, the refresh token expires after 7 days.")
    return EXIT_OK


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--account", required=True, help="the central Google account's email")
    parser.add_argument("--calendar-id", required=True, help="the dedicated calendar's ID")
    parser.add_argument("--client-file", type=Path, help="the Desktop OAuth client JSON")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    root: Path = ROOT_DIR,
    environ: dict[str, str] | None = None,
    input_fn: Callable[[str], str] = input,
    open_browser: bool = True,
) -> int:
    args = parse_args(argv)
    try:
        return run(
            args,
            root=root,
            environ=os.environ if environ is None else environ,
            input_fn=input_fn,
            open_browser=open_browser,
        )
    except Stop as stop:
        say(f"Stopped: {stop}. .env was not changed.")
        return stop.code
    except KeyboardInterrupt:
        say("Interrupted. .env was not changed.")
        return EXIT_INTERRUPTED
    except Exception as error:  # no traceback: it could quote a secret
        say(f"Error: {type(error).__name__}. .env was not changed.")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
