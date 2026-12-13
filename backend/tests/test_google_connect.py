"""scripts/google_connect.py: the one-time Google sign-in that saves the refresh token.

The real InstalledAppFlow runs, with its real callback server on 127.0.0.1. A fake
browser plays the user (it follows the redirect with a chosen reply), and Google's
endpoints are answered by a fake transport mounted under requests, so no test reaches
Google or opens a browser. Each test works in its own Git repository under tmp_path.
"""

import base64
import hashlib
import json
import logging
import shutil
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import wsgiref.simple_server
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
import requests
from google_auth_oauthlib import flow as flow_module

from app.google_calendar import SCOPE

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import google_connect  # noqa: E402

ACCOUNT = "central.account@example.com"
CALENDAR_ID = "abc123def456@group.calendar.google.com"
DEDICATED = "abc123def456%40group.calendar.google.com"  # as it appears in the URL path
CLIENT_ID = "test-client.apps.googleusercontent.com"
# Values that must never be printed or logged.
CLIENT_SECRET = "client-secret-never-shown"
AUTH_CODE = "auth-code-never-shown"
ACCESS_TOKEN = "access-token-never-shown"
FRESH_ACCESS_TOKEN = "fresh-access-token-never-shown"
REFRESH_TOKEN = "1//refresh-token-never-shown_0123456789"

ENV_TEXT = (
    "# Local settings (test)\n"
    "DATABASE_URL=postgresql+asyncpg://app:pw@127.0.0.1:5433/booking\n"
    "\n"
    'ROOM_NAME="Classroom"\n'
    "OFFICE_TIMEZONE=Asia/Kuwait\n"
    "SLOT_MINUTES=30\n"
    "BREVO_SENDER_NAME='Meeting Room Booking'  # a comment\n"
)
GIT = shutil.which("git")

# Connections a browser, a pre-connection or security software may open to the callback
# listener before Google's reply: what each one sends (empty is closed at once; the
# others stay open until the listener drops them).
RAW_CONNECTIONS = {
    "empty": b"",
    "idle": b"",
    "partial_line": b"GET /?state=",
    "partial_headers": b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n",
}
# Complete requests that are not the sign-in reply.
PROBES = {"favicon": "favicon.ico", "bare": ""}
pytestmark = pytest.mark.skipif(GIT is None, reason="git is needed for the ignore checks")


# --- A fake Google ------------------------------------------------------------------------


@dataclass
class Sent:
    method: str
    url: str
    headers: dict[str, str]
    body: str

    def all_text(self) -> str:
        """Everything that went over the wire, Basic credentials decoded."""
        text = f"{self.url} {self.headers} {self.body}"
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Basic "):
            text += " " + base64.b64decode(auth[6:]).decode()
        return text


@dataclass
class Google:
    """Scripted answers of Google's token endpoint and Calendar API."""

    # consent | forged_state | missing_state | two_states | denied | silent
    callback: str = "consent"
    # Connections made before the reply, in order: keys of RAW_CONNECTIONS and PROBES.
    before: tuple[str, ...] = ()
    held: list[socket.socket] = field(default_factory=list)
    token_status: int = 200
    token_scope: str = SCOPE
    issue_refresh_token: bool = True
    refresh_status: int = 200
    calendar_status: int = 200
    calendar_summary: str = "Meeting Room Bookings"
    calendar_role: str = "owner"
    calendar_timezone: str = "Asia/Kuwait"
    error_description: str = "x"
    sent: list[Sent] = field(default_factory=list)
    auth_url: str = ""
    threads: list[threading.Thread] = field(default_factory=list)

    # The browser: follows the redirect to the local callback server.
    def open(self, url: str, new: int = 0, autoraise: bool = True) -> bool:
        self.auth_url = url
        query = parse_qs(urlsplit(url).query)
        redirect, state = query["redirect_uri"][0], query["state"][0]
        reply = {
            "consent": [("state", state), ("code", AUTH_CODE), ("scope", SCOPE)],
            "forged_state": [("state", "forged-state"), ("code", AUTH_CODE), ("scope", SCOPE)],
            "missing_state": [("code", AUTH_CODE), ("scope", SCOPE)],
            "two_states": [("state", state), ("state", state), ("code", AUTH_CODE)],
            "denied": [("state", state), ("error", "access_denied")],
        }.get(self.callback)
        # Raw connections are queued now, in order, ahead of everything else.
        port = urlsplit(redirect).port
        for kind in (k for k in self.before if k in RAW_CONNECTIONS):
            conn = socket.create_connection(("127.0.0.1", port), timeout=10)
            if RAW_CONNECTIONS[kind]:
                conn.sendall(RAW_CONNECTIONS[kind])
            if kind == "empty":
                conn.close()
            else:
                self.held.append(conn)  # left open: the listener must drop it itself
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        addresses = [f"{redirect}{PROBES[k]}" for k in self.before if k in PROBES]
        if reply is not None:
            addresses.append(f"{redirect}?{urlencode(reply)}")

        def browse() -> None:
            for address in addresses:
                try:
                    opener.open(address, timeout=10).read()
                except (urllib.error.URLError, OSError):
                    pass  # a 404 for a probe, a 400 for a forged reply, a closed listener

        thread = threading.Thread(target=browse)
        thread.start()
        self.threads.append(thread)
        return True

    # requests' transport: every HTTPS request any session makes ends here.
    def send(self, request: requests.PreparedRequest, **_kwargs: object) -> requests.Response:
        body = request.body or ""
        body = body.decode() if isinstance(body, bytes) else body
        self.sent.append(Sent(request.method or "", request.url or "", dict(request.headers), body))
        url = request.url or ""
        if url == google_connect.TOKEN_URI:
            form = parse_qs(body)
            if form.get("grant_type") == ["authorization_code"]:
                if self.token_status != 200:
                    return self.answer(
                        request,
                        self.token_status,
                        {"error": "invalid_grant", "error_description": self.error_description},
                    )
                token = {
                    "access_token": ACCESS_TOKEN,
                    "expires_in": 3599,
                    "scope": self.token_scope,
                    "token_type": "Bearer",
                }
                if self.issue_refresh_token:
                    token["refresh_token"] = REFRESH_TOKEN
                return self.answer(request, 200, token)
            if self.refresh_status != 200:
                return self.answer(request, self.refresh_status, {"error": "invalid_grant"})
            return self.answer(
                request,
                200,
                {
                    "access_token": FRESH_ACCESS_TOKEN,
                    "expires_in": 3599,
                    "scope": SCOPE,
                    "token_type": "Bearer",
                },
            )
        if url.startswith(f"{google_connect.CALENDAR_API}/calendars/{DEDICATED}/events?"):
            if self.calendar_status != 200:
                return self.answer(
                    request,
                    self.calendar_status,
                    {"error": {"errors": [{"reason": "notFound"}], "code": self.calendar_status}},
                )
            return self.answer(
                request,
                200,
                {
                    "summary": self.calendar_summary,
                    "accessRole": self.calendar_role,
                    "timeZone": self.calendar_timezone,
                },
            )
        raise AssertionError(f"unexpected request to {url}")

    @staticmethod
    def answer(request: requests.PreparedRequest, status: int, body: object) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        response.headers["Content-Type"] = "application/json"
        response.encoding = "utf-8"
        response.url = request.url or ""
        response.request = request
        return response

    def token_requests(self) -> list[Sent]:
        return [s for s in self.sent if s.url == google_connect.TOKEN_URI]

    def code_exchange(self) -> dict[str, list[str]]:
        (exchange,) = [s for s in self.token_requests() if "authorization_code" in s.body]
        return parse_qs(exchange.body)

    def join(self) -> None:
        for thread in self.threads:
            thread.join(timeout=10)
        for conn in self.held:
            conn.close()


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Iterator[Google]:
    fake = Google()
    monkeypatch.setattr(flow_module.webbrowser, "get", lambda *_args: fake)
    # Drop idle or unfinished callback connections quickly (the script uses 5 s).
    monkeypatch.setattr(google_connect.CallbackHandler, "timeout", 0.5)
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter, "send", lambda _self, request, **kw: fake.send(request)
    )
    yield fake
    fake.join()


# --- A repository with a .env, and a client file outside it -------------------------------


def git(root: Path, *args: str) -> None:
    subprocess.run([GIT, "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".env\n.env.*\n", encoding="utf-8")
    (root / ".env").write_bytes(ENV_TEXT.encode())
    # The .env under test is the only source of settings.
    for name in (
        "DATABASE_URL",
        "ROOM_NAME",
        "OFFICE_TIMEZONE",
        "SLOT_MINUTES",
        *google_connect.ENV_KEYS,
    ):
        monkeypatch.delenv(name, raising=False)
    return root


def write_client(path: Path, **overrides: object) -> Path:
    installed = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "auth_uri": google_connect.AUTH_URI,
        "token_uri": google_connect.TOKEN_URI,
        "redirect_uris": ["http://localhost"],
    } | overrides
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"installed": installed}), encoding="utf-8")
    return path


@pytest.fixture
def client_file(tmp_path: Path) -> Path:
    return write_client(tmp_path / "secrets" / "client.json")


def terminal(confirm: str = "yes", client_file: str | None = None) -> Callable[[str], str]:
    """Your answers at the prompts: the client file's path, then the account confirmation."""

    def answer(question: str) -> str:
        if question.startswith("Path of"):
            assert client_file is not None, "the script asked for the client file unexpectedly"
            return client_file
        assert ACCOUNT in question, f"unexpected prompt: {question}"
        return confirm

    return answer


def connect(
    repo: Path,
    client_file: Path | None,
    *extra: str,
    input_fn: Callable[[str], str] | None = None,
) -> int:
    argv = ["--account", ACCOUNT, "--calendar-id", CALENDAR_ID, *extra]
    if client_file is not None:
        argv += ["--client-file", str(client_file)]
    return google_connect.main(
        argv, root=repo, environ={}, input_fn=input_fn or terminal(), open_browser=True
    )


def env_after(repo: Path) -> str:
    return (repo / ".env").read_text(encoding="utf-8")


# --- The sign-in: PKCE, state, scope, loopback -------------------------------------------


def test_a_successful_connection_saves_the_three_settings_and_nothing_else(
    repo: Path, client_file: Path, google: Google
) -> None:
    assert connect(repo, client_file) == 0

    lines = env_after(repo).splitlines(keepends=True)
    original = ENV_TEXT.splitlines(keepends=True)
    assert lines[: len(original)] == original  # every original byte kept, in order
    assert lines[len(original) :] == [
        "\n",
        google_connect.ENV_HEADER + "\n",
        f"GOOGLE_CALENDAR_ID={CALENDAR_ID}\n",
        f"GOOGLE_OAUTH_CLIENT_FILE='{client_file.resolve().as_posix()}'\n",
        f"GOOGLE_OAUTH_REFRESH_TOKEN={REFRESH_TOKEN}\n",
    ]


def test_the_sign_in_uses_pkce_s256_offline_access_consent_and_only_the_calendar_scope(
    repo: Path, client_file: Path, google: Google
) -> None:
    assert connect(repo, client_file) == 0

    query = {key: values[0] for key, values in parse_qs(urlsplit(google.auth_url).query).items()}
    assert google.auth_url.startswith(google_connect.AUTH_URI + "?")
    assert query["response_type"] == "code"
    assert query["client_id"] == CLIENT_ID
    assert query["scope"] == SCOPE  # exactly one scope
    assert query["access_type"] == "offline"
    assert query["prompt"] == "consent"
    assert query["login_hint"] == ACCOUNT
    assert query["code_challenge_method"] == "S256"
    assert len(query["state"]) >= 20
    # The callback goes to the loopback address, on the port the OS assigned.
    redirect = urlsplit(query["redirect_uri"])
    assert (redirect.scheme, redirect.hostname) == ("http", "127.0.0.1")
    assert redirect.port and redirect.port > 0

    # The code exchange proves the challenge: S256(verifier) == code_challenge.
    exchange = google.code_exchange()
    verifier = exchange["code_verifier"][0]
    assert 43 <= len(verifier) <= 128
    digest = hashlib.sha256(verifier.encode()).digest()
    assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == query["code_challenge"]
    assert exchange["code"] == [AUTH_CODE]
    assert exchange["redirect_uri"] == [query["redirect_uri"]]


def test_the_callback_server_listens_on_127_0_0_1_on_an_os_assigned_port(
    repo: Path, client_file: Path, google: Google, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound: list[tuple[str, int, tuple[str, int]]] = []
    real_make_server = wsgiref.simple_server.make_server

    def spy(host: str, port: int, *args: object, **kwargs: object):
        server = real_make_server(host, port, *args, **kwargs)
        bound.append((host, port, server.server_address))
        return server

    monkeypatch.setattr(flow_module.wsgiref.simple_server, "make_server", spy)

    assert connect(repo, client_file) == 0

    ((host, port, address),) = bound
    assert (host, port) == ("127.0.0.1", 0)  # loopback only; 0 = the OS picks the port
    assert address[0] == "127.0.0.1" and address[1] > 0


def test_a_reply_with_another_state_is_refused_before_any_token_request(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    google.callback = "forged_state"

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert "state mismatch" in capsys.readouterr().out
    assert google.token_requests() == []
    assert env_after(repo) == ENV_TEXT


def test_a_denied_consent_stops_without_saving(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    google.callback = "denied"

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert "denied" in capsys.readouterr().out
    assert google.token_requests() == []
    assert env_after(repo) == ENV_TEXT


@pytest.mark.parametrize("granted", ["openid", "https://www.googleapis.com/auth/calendar.readonly"])
def test_a_grant_without_the_calendar_permission_stops(
    repo: Path,
    client_file: Path,
    google: Google,
    granted: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.token_scope = granted

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert "calendar.events.owned" in capsys.readouterr().out
    assert env_after(repo) == ENV_TEXT


def test_the_granted_scope_is_also_checked_explicitly() -> None:
    @dataclass
    class Credentials:
        granted_scopes: object
        refresh_token: object = REFRESH_TOKEN

    google_connect.check_granted(Credentials([SCOPE]))
    google_connect.check_granted(Credentials(f"openid {SCOPE}"))
    for granted in (None, [], ["openid"], "openid"):
        with pytest.raises(google_connect.Stop, match="calendar.events.owned"):
            google_connect.check_granted(Credentials(granted))
    with pytest.raises(google_connect.Stop, match="no refresh token"):
        google_connect.check_granted(Credentials([SCOPE], refresh_token=None))


def test_without_a_refresh_token_nothing_is_saved(
    repo: Path, client_file: Path, google: Google
) -> None:
    google.issue_refresh_token = False

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED
    assert env_after(repo) == ENV_TEXT


def test_no_sign_in_within_the_time_limit_stops(client_file: Path, google: Google) -> None:
    google.callback = "silent"  # the browser never comes back
    flow = google_connect.build_flow(google_connect.load_client_config(client_file))

    with pytest.raises(google_connect.Stop, match="No sign-in arrived"):
        google_connect.sign_in(flow, ACCOUNT, timeout_seconds=1)


def test_the_sign_in_waits_up_to_fifteen_minutes() -> None:
    assert google_connect.SIGN_IN_TIMEOUT_SECONDS == 900


@pytest.mark.parametrize(
    "before",
    [
        ("empty",),
        ("idle",),
        ("partial_line",),
        ("partial_headers",),
        ("favicon", "bare"),
        ("empty", "partial_line", "idle", "partial_headers", "favicon", "bare"),
    ],
)
def test_connections_before_the_reply_do_not_use_up_the_sign_in(
    repo: Path,
    client_file: Path,
    google: Google,
    before: tuple[str, ...],
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    google.before = before

    with caplog.at_level(logging.DEBUG):
        assert connect(repo, client_file) == 0

    assert google.code_exchange()["code"] == [AUTH_CODE]
    assert f"GOOGLE_OAUTH_REFRESH_TOKEN={REFRESH_TOKEN}" in env_after(repo)
    # Neither the sign-in address nor the reply's state or code is printed or logged.
    state = parse_qs(urlsplit(google.auth_url).query)["state"][0]
    output = capsys.readouterr()
    for value in (google.auth_url, state, AUTH_CODE):
        assert value not in output.out
        assert value not in output.err
        assert value not in caplog.text


@pytest.mark.parametrize("callback", ["forged_state", "missing_state", "two_states"])
def test_a_reply_without_exactly_this_sign_ins_state_stops_before_any_token_request(
    repo: Path,
    client_file: Path,
    google: Google,
    callback: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.callback = callback
    google.before = ("empty", "favicon")  # the check still applies after other connections

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert "state mismatch" in capsys.readouterr().out
    assert google.token_requests() == []
    assert env_after(repo) == ENV_TEXT


def test_a_genuine_timeout_stops_and_reports_only_counts(
    repo: Path,
    client_file: Path,
    google: Google,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.callback = "silent"  # Google never redirects back
    google.before = ("empty", "favicon")
    monkeypatch.setattr(google_connect, "SIGN_IN_TIMEOUT_SECONDS", 2)

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert (
        "No sign-in arrived within 2 seconds (connections to the listener: 2, without a "
        "complete request: 1, other requests ignored: 1)"
    ) in capsys.readouterr().out
    assert google.token_requests() == []
    assert env_after(repo) == ENV_TEXT


@pytest.mark.parametrize(
    ("callback", "before"),
    [
        ("silent", ()),
        ("silent", ("partial_line", "idle")),
        ("forged_state", ("empty",)),
        ("missing_state", ()),
        ("denied", ("empty",)),
    ],
)
def test_no_credentials_are_persisted_after_a_failed_sign_in(
    repo: Path,
    client_file: Path,
    google: Google,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    callback: str,
    before: tuple[str, ...],
) -> None:
    google.callback, google.before = callback, before
    monkeypatch.setattr(google_connect, "SIGN_IN_TIMEOUT_SECONDS", 2)
    files_before = {p for p in tmp_path.rglob("*") if ".git" not in p.parts}

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert (repo / ".env").read_bytes() == ENV_TEXT.encode()
    files_after = {p for p in tmp_path.rglob("*") if ".git" not in p.parts}
    assert files_after == files_before  # no temporary or token file left behind
    for path in files_after:
        if path.is_file():
            data = path.read_bytes()
            assert REFRESH_TOKEN.encode() not in data and AUTH_CODE.encode() not in data
    assert google.token_requests() == []  # no code was ever exchanged


def test_the_flow_is_built_for_pkce_and_ignores_proxy_and_ca_variables(
    client_file: Path,
) -> None:
    flow = google_connect.build_flow(google_connect.load_client_config(client_file))

    assert flow.autogenerate_code_verifier is True
    assert flow.oauth2session.scope == [SCOPE]
    assert flow.oauth2session.trust_env is False
    assert flow.client_config["token_uri"] == google_connect.TOKEN_URI


# --- Checks with the new credentials -------------------------------------------------------


def test_you_confirm_the_account_after_the_browser_and_before_any_calendar_request(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[tuple[str, str, list[str]]] = []

    def answer(question: str) -> str:
        asked.append((question, google.auth_url, [s.url for s in google.sent]))
        return "yes"

    assert connect(repo, client_file, input_fn=answer) == 0

    ((question, auth_url, sent_before),) = asked
    assert ACCOUNT in question
    assert auth_url  # the browser step already happened
    assert sent_before == [google_connect.TOKEN_URI]  # only the code exchange so far
    out = capsys.readouterr().out
    assert "Account confirmed by you" in out and "cannot verify" in out


@pytest.mark.parametrize("reply", ["no", "", "y", "yes please", ACCOUNT, "someone@example.com"])
def test_without_a_clear_yes_nothing_more_is_sent_and_nothing_is_saved(
    repo: Path, client_file: Path, google: Google, reply: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert connect(repo, client_file, input_fn=terminal(confirm=reply)) == (
        google_connect.EXIT_STOPPED
    )

    assert "did not confirm" in capsys.readouterr().out
    assert [s.url for s in google.sent] == [google_connect.TOKEN_URI]  # no refresh, no calendar
    assert env_after(repo) == ENV_TEXT


@pytest.mark.parametrize("reply", ["yes", "Yes", " YES "])
def test_yes_in_any_case_confirms(
    repo: Path, client_file: Path, google: Google, reply: str
) -> None:
    assert connect(repo, client_file, input_fn=terminal(confirm=reply)) == 0


def test_an_ended_input_stream_is_not_a_confirmation(
    repo: Path, client_file: Path, google: Google
) -> None:
    def closed(question: str) -> str:
        raise EOFError

    assert connect(repo, client_file, input_fn=closed) == google_connect.EXIT_STOPPED
    assert env_after(repo) == ENV_TEXT


def test_ctrl_c_at_the_confirmation_saves_nothing(
    repo: Path, client_file: Path, google: Google
) -> None:
    def interrupted(question: str) -> str:
        raise KeyboardInterrupt

    assert connect(repo, client_file, input_fn=interrupted) == google_connect.EXIT_INTERRUPTED
    assert env_after(repo) == ENV_TEXT


def test_the_primary_calendar_is_never_read(repo: Path, client_file: Path, google: Google) -> None:
    assert connect(repo, client_file) == 0

    assert not any("/calendars/primary" in s.url for s in google.sent)


@pytest.mark.parametrize(
    ("status", "role"), [(404, "owner"), (403, "owner"), (200, "reader"), (200, "writer")]
)
def test_an_unreadable_or_unowned_calendar_stops(
    repo: Path,
    client_file: Path,
    google: Google,
    status: int,
    role: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.calendar_status, google.calendar_role = status, role

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    out = capsys.readouterr().out
    assert "dedicated calendar" in out
    assert env_after(repo) == ENV_TEXT


@pytest.mark.parametrize(
    "summary",
    ["Meeting Room Bookings (old)", "meeting room bookings", "Meeting Room Bookings ", ""],
)
def test_a_calendar_with_another_title_stops(
    repo: Path,
    client_file: Path,
    google: Google,
    summary: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.calendar_summary = summary

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert 'title is not exactly "Meeting Room Bookings"' in capsys.readouterr().out
    assert env_after(repo) == ENV_TEXT


def test_a_refused_refresh_token_stops(repo: Path, client_file: Path, google: Google) -> None:
    google.refresh_status = 400

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED
    assert env_after(repo) == ENV_TEXT


def test_calendar_checks_use_the_fresh_token_and_fetch_no_event(
    repo: Path, client_file: Path, google: Google
) -> None:
    assert connect(repo, client_file) == 0

    (call,) = [s for s in google.sent if s.url.startswith(google_connect.CALENDAR_API)]
    assert call.method == "GET"
    assert call.headers["Authorization"] == f"Bearer {FRESH_ACCESS_TOKEN}"
    assert "fields=summary%2CaccessRole%2CtimeZone" in call.url
    assert f"/calendars/{DEDICATED}/events?" in call.url


def test_another_calendar_time_zone_is_reported_not_fatal(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    google.calendar_timezone = "Europe/London"

    assert connect(repo, client_file) == 0
    assert "Europe/London" in capsys.readouterr().out


# --- .env: preserved, atomic, ignored by Git -----------------------------------------------


def test_existing_google_lines_are_replaced_in_place_and_other_lines_kept() -> None:
    text = (
        "# top\r\n"
        "A=1\r\n"
        "GOOGLE_OAUTH_REFRESH_TOKEN=old\r\n"
        "B='two words'\r\n"
        "export GOOGLE_CALENDAR_ID=old@group.calendar.google.com\r\n"
        "C=3"
    )
    values = {
        "GOOGLE_CALENDAR_ID": "new",
        "GOOGLE_OAUTH_CLIENT_FILE": "'C:/x/c.json'",
        "GOOGLE_OAUTH_REFRESH_TOKEN": "tok",
    }

    assert google_connect.updated_env(text, values) == (
        "# top\r\n"
        "A=1\r\n"
        "GOOGLE_OAUTH_REFRESH_TOKEN=tok\r\n"
        "B='two words'\r\n"
        "GOOGLE_CALENDAR_ID=new\r\n"
        "C=3\r\n"
        "\r\n"
        f"{google_connect.ENV_HEADER}\r\n"
        "GOOGLE_OAUTH_CLIENT_FILE='C:/x/c.json'\r\n"
    )


def test_a_key_set_twice_in_env_is_refused() -> None:
    with pytest.raises(google_connect.Stop, match="more than once"):
        google_connect.updated_env(
            "GOOGLE_CALENDAR_ID=a\nGOOGLE_CALENDAR_ID=b\n", {"GOOGLE_CALENDAR_ID": "c"}
        )


def test_reconnecting_replaces_the_saved_values(
    repo: Path, client_file: Path, google: Google
) -> None:
    assert connect(repo, client_file) == 0
    first = env_after(repo)
    (repo / ".env").write_text(
        first.replace(REFRESH_TOKEN, "1//older-token_0123456789"), encoding="utf-8"
    )

    assert connect(repo, client_file) == 0
    assert env_after(repo) == first  # same lines, same order, new token in place


def test_a_change_to_another_setting_is_never_written() -> None:
    before = {"A": "1", "B": "2"}
    expected = {"GOOGLE_CALENDAR_ID": "x"}
    google_connect.check_env_round_trip(before, before | expected, expected)
    with pytest.raises(google_connect.Stop, match="would change B"):
        google_connect.check_env_round_trip(before, {"A": "1", "B": "3"} | expected, expected)
    with pytest.raises(google_connect.Stop, match="would change B"):
        google_connect.check_env_round_trip(before, {"A": "1"} | expected, expected)
    with pytest.raises(google_connect.Stop, match="read back"):
        google_connect.check_env_round_trip(before, before | {"GOOGLE_CALENDAR_ID": "y"}, expected)


def test_a_failed_replace_leaves_env_untouched_and_no_temporary_file(
    repo: Path, client_file: Path, google: Google, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: object) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(google_connect.os, "replace", fail)

    assert connect(repo, client_file) == google_connect.EXIT_ERROR
    assert env_after(repo) == ENV_TEXT
    assert sorted(p.name for p in repo.iterdir()) == [".env", ".git", ".gitignore"]


def test_env_changed_meanwhile_is_not_overwritten(repo: Path) -> None:
    target = repo / ".env"
    original = target.read_bytes()

    def someone_edits(_candidate: Path) -> None:
        target.write_bytes(original + b"EDITED=1\n")

    with pytest.raises(google_connect.Stop, match="changed while"):
        google_connect.write_env_atomically(
            target,
            original,
            "NEW=1\n",
            check_ignored=lambda _p: None,
            check_candidate=someone_edits,
        )
    assert target.read_bytes() == original + b"EDITED=1\n"
    assert sorted(p.name for p in repo.iterdir()) == [".env", ".git", ".gitignore"]


def test_the_replacement_is_one_rename_of_a_complete_file_in_the_same_folder(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = repo / ".env"
    original = target.read_bytes()
    renames: list[tuple[Path, Path, bytes]] = []
    real_replace = google_connect.os.replace

    def spy(source: str, destination: str) -> None:
        renames.append((Path(source), Path(destination), Path(source).read_bytes()))
        real_replace(source, destination)

    monkeypatch.setattr(google_connect.os, "replace", spy)

    google_connect.write_env_atomically(
        target,
        original,
        "NEW=1\n",
        check_ignored=lambda _p: None,
        check_candidate=lambda _p: None,
    )

    ((source, destination, content),) = renames
    assert source.parent == target.parent and destination == target
    assert source.name.startswith(".env.") and source.name.endswith(".tmp")
    assert content == b"NEW=1\n" == target.read_bytes()


def test_env_must_be_ignored_by_git(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".gitignore").write_text("", encoding="utf-8")

    assert connect(repo, client_file) != 0

    assert "does not ignore .env" in capsys.readouterr().out
    assert google.auth_url == ""  # stopped before any sign-in
    assert env_after(repo) == ENV_TEXT


def test_a_tracked_env_is_refused_even_if_ignored(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    git(repo, "add", "-f", ".env")

    assert connect(repo, client_file) != 0

    assert "tracked by Git" in capsys.readouterr().out
    assert google.auth_url == ""
    assert env_after(repo) == ENV_TEXT


def test_a_temporary_file_git_would_not_ignore_stops_before_the_browser(
    repo: Path, client_file: Path, google: Google, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")  # .env.*.tmp not ignored

    assert connect(repo, client_file) == google_connect.EXIT_STOPPED

    assert f"Git does not ignore {google_connect.ENV_TEMP_EXAMPLE}" in capsys.readouterr().out
    assert google.auth_url == ""  # no browser, no sign-in
    assert google.sent == []
    assert env_after(repo) == ENV_TEXT
    assert sorted(p.name for p in repo.iterdir()) == [".env", ".git", ".gitignore"]


def test_git_checks_run_before_the_browser_and_again_on_the_real_files_before_writing(
    repo: Path, client_file: Path, google: Google, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks: list[tuple[str, bool]] = []
    real_check = google_connect.check_git_ignores

    def spy(root: Path, path: Path) -> None:
        checks.append((path.relative_to(root).as_posix(), google.auth_url == ""))
        real_check(root, path)

    monkeypatch.setattr(google_connect, "check_git_ignores", spy)

    assert connect(repo, client_file) == 0

    preflight, before_writing = checks[:2], checks[2:]
    assert preflight == [(".env", True), (google_connect.ENV_TEMP_EXAMPLE, True)]
    (env_again, _), (temporary, _) = before_writing
    assert env_again == ".env"
    assert temporary.startswith(".env.") and temporary.endswith(".tmp")
    assert temporary != google_connect.ENV_TEMP_EXAMPLE  # the actual file, not the example
    assert [before_browser for _, before_browser in before_writing] == [False, False]


def test_a_temporary_file_git_would_not_ignore_gets_no_secret(repo: Path) -> None:
    target = repo / ".env"
    original = target.read_bytes()
    seen: list[tuple[Path, bytes]] = []

    def check_ignored(path: Path) -> None:
        seen.append((path, path.read_bytes()))
        if path != target:
            raise google_connect.Stop("Git does not ignore it")

    with pytest.raises(google_connect.Stop):
        google_connect.write_env_atomically(
            target,
            original,
            f"GOOGLE_OAUTH_REFRESH_TOKEN={REFRESH_TOKEN}\n",
            check_ignored=check_ignored,
            check_candidate=lambda _p: pytest.fail("the candidate must not be written"),
        )

    (checked_target, _), (candidate, candidate_bytes) = seen
    assert checked_target == target and candidate.parent == repo
    assert candidate_bytes == b""  # checked while still empty
    assert target.read_bytes() == original
    assert sorted(p.name for p in repo.iterdir()) == [".env", ".git", ".gitignore"]


def test_without_git_nothing_is_attempted(
    repo: Path, client_file: Path, google: Google, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(google_connect.shutil, "which", lambda _name: None)

    assert connect(repo, client_file) == google_connect.EXIT_NOT_STARTED
    assert google.auth_url == ""


def test_google_settings_in_the_environment_are_refused(repo: Path, client_file: Path) -> None:
    code = google_connect.main(
        ["--account", ACCOUNT, "--calendar-id", CALENDAR_ID, "--client-file", str(client_file)],
        root=repo,
        environ={"GOOGLE_OAUTH_REFRESH_TOKEN": "x"},
    )
    assert code == google_connect.EXIT_NOT_STARTED


def test_the_office_time_zone_must_be_kuwait(repo: Path, client_file: Path, google: Google) -> None:
    (repo / ".env").write_text(ENV_TEXT.replace("Asia/Kuwait", "Europe/London"), encoding="utf-8")

    assert connect(repo, client_file) == google_connect.EXIT_NOT_STARTED
    assert google.auth_url == ""


# --- The client file -------------------------------------------------------------------------


def test_the_client_file_path_can_be_typed_at_the_prompt(
    repo: Path, client_file: Path, google: Google
) -> None:
    pasted = f'"{client_file}"'  # as "Copy as path" pastes it
    assert connect(repo, None, input_fn=terminal(client_file=pasted)) == 0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"token_uri": "https://evil.example/token"}, "not Google's"),
        ({"auth_uri": "http://accounts.google.com/o/oauth2/auth"}, "not Google's"),
        ({"client_secret": ""}, "Desktop app"),
    ],
)
def test_a_client_file_with_other_endpoints_or_no_secret_is_refused(
    tmp_path: Path, change: dict[str, str], message: str
) -> None:
    path = write_client(tmp_path / "secrets" / "bad.json", **change)

    with pytest.raises(google_connect.Stop, match=message) as stopped:
        google_connect.load_client_config(path)
    assert CLIENT_SECRET not in str(stopped.value)


def test_a_web_client_or_unreadable_file_is_refused_without_quoting_it(tmp_path: Path) -> None:
    web = tmp_path / "web.json"
    web.write_text(json.dumps({"web": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}}))
    broken = tmp_path / "broken.json"
    broken.write_text(f"not json {CLIENT_SECRET}")

    for path in (web, broken, tmp_path / "missing.json"):
        with pytest.raises(google_connect.Stop) as stopped:
            google_connect.load_client_config(path)
        assert CLIENT_SECRET not in str(stopped.value)


def test_a_client_file_inside_the_repository_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    monkeypatch.setattr(google_connect, "ROOT_DIR", repository)
    inside = write_client(repository / "client.json")

    with pytest.raises(google_connect.Stop, match="outside the repository"):
        google_connect.load_client_config(inside)


# --- Secrets ------------------------------------------------------------------------------


SECRETS = (CLIENT_SECRET, AUTH_CODE, ACCESS_TOKEN, FRESH_ACCESS_TOKEN, REFRESH_TOKEN)


@pytest.mark.parametrize(
    "scenario",
    [
        "success",
        "forged_state",
        "denied",
        "token_error",
        "wrong_scope",
        "not_confirmed",
        "unreadable_calendar",
    ],
)
def test_no_secret_is_ever_printed_or_logged(
    repo: Path,
    client_file: Path,
    google: Google,
    scenario: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    if scenario in ("forged_state", "denied"):
        google.callback = scenario
    elif scenario == "token_error":
        google.token_status = 400
        google.error_description = f"echo {CLIENT_SECRET} {AUTH_CODE}"
    elif scenario == "wrong_scope":
        google.token_scope = "openid"
    elif scenario == "unreadable_calendar":
        google.calendar_status = 404
    confirm = "no" if scenario == "not_confirmed" else "yes"

    with caplog.at_level(logging.DEBUG):
        connect(repo, client_file, input_fn=terminal(confirm=confirm))
    output = capsys.readouterr()

    exchange = [s for s in google.token_requests() if "authorization_code" in s.body]
    verifier = parse_qs(exchange[0].body)["code_verifier"][0] if exchange else "-no-verifier-"
    for secret in (*SECRETS, verifier):
        assert secret not in output.out
        assert secret not in output.err
        assert secret not in caplog.text


def test_secrets_go_only_where_they_belong(repo: Path, client_file: Path, google: Google) -> None:
    assert connect(repo, client_file) == 0

    for sent in google.sent:
        text = sent.all_text()
        if sent.url == google_connect.TOKEN_URI:
            assert ACCESS_TOKEN not in text and FRESH_ACCESS_TOKEN not in text
        else:  # the Calendar API never sees the client secret, the code or the refresh token
            for secret in (CLIENT_SECRET, AUTH_CODE, REFRESH_TOKEN):
                assert secret not in text


def test_no_token_file_is_left_anywhere(
    repo: Path, client_file: Path, google: Google, tmp_path: Path
) -> None:
    before = {p for p in tmp_path.rglob("*") if ".git" not in p.parts}

    assert connect(repo, client_file) == 0

    after = {p for p in tmp_path.rglob("*") if ".git" not in p.parts}
    assert after == before  # .env was replaced in place; nothing else was created
    holding_token = [p for p in after if p.is_file() and REFRESH_TOKEN.encode() in p.read_bytes()]
    assert holding_token == [repo / ".env"]
