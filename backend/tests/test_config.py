"""Settings validation. Each test builds Settings directly, ignoring the .env file."""

import secrets
from datetime import time

import pytest
from pydantic import ValidationError

from app.config import Settings

REQUIRED = {
    "database_url": "postgresql+asyncpg://u:p@localhost/db",
    "room_name": "Classroom",
    "office_timezone": "Asia/Kuwait",
    "slot_minutes": 30,
}

RULE_VARS = (
    "OFFICE_OPEN",
    "OFFICE_CLOSE",
    "WORKING_DAYS",
    "MAX_BOOKING_MINUTES",
    "MAX_ADVANCE_DAYS",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in RULE_VARS:
        monkeypatch.delenv(name, raising=False)


def make(**overrides: object) -> Settings:
    return Settings(_env_file=None, **{**REQUIRED, **overrides})


def test_optional_rules_default_to_not_enforced() -> None:
    settings = make()

    assert settings.office_open is None
    assert settings.office_close is None
    assert settings.working_days is None
    assert settings.max_booking_minutes is None
    assert settings.max_advance_days is None


def test_technical_maximum_duration_defaults_to_eight_hours() -> None:
    assert make().max_booking_duration_hours == 8


def test_technical_maximum_duration_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAX_BOOKING_DURATION_HOURS", "12")

    assert make().max_booking_duration_hours == 12


def test_rules_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFICE_OPEN", "08:00")
    monkeypatch.setenv("OFFICE_CLOSE", "17:30")
    monkeypatch.setenv("WORKING_DAYS", "thu, sun,MON")
    monkeypatch.setenv("MAX_BOOKING_MINUTES", "120")

    settings = make()

    assert settings.office_open == time(8, 0)
    assert settings.office_close == time(17, 30)
    assert settings.working_days == ["mon", "thu", "sun"]
    assert settings.max_booking_minutes == 120


def test_empty_environment_value_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ADVANCE_DAYS", "")

    assert make().max_advance_days is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"office_timezone": "Mars/Olympus"},
        {"slot_minutes": 7},
        {"slot_minutes": 0},
        {"office_open": "08:00"},  # close missing
        {"office_open": "18:00", "office_close": "08:00"},
        {"office_open": "08:10", "office_close": "17:00"},  # off the slot grid
        {"working_days": "mon,funday"},
        {"max_booking_minutes": 45},  # not a multiple of the slot
        {"max_advance_days": 0},
        {"max_booking_duration_hours": 0},
        {"max_booking_duration_hours": -1},
        {"slot_minutes": 120, "max_booking_duration_hours": 1},  # no slot fits
    ],
)
def test_invalid_settings_are_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make(**overrides)


def test_throttle_secret_has_no_default_and_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LOGIN_THROTTLE_HASH_SECRET", raising=False)
    assert make().login_throttle_hash_secret is None  # the API refuses to start like this

    secret = secrets.token_urlsafe(48)
    monkeypatch.setenv("LOGIN_THROTTLE_HASH_SECRET", secret)
    assert make().login_throttle_hash_secret.get_secret_value() == secret


def test_throttle_secret_is_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = secrets.token_urlsafe(48)
    settings = make(login_throttle_hash_secret=secret)

    for shown in (repr(settings), str(settings), settings.model_dump_json()):
        assert secret not in shown


def test_short_throttle_secret_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make(login_throttle_hash_secret="x" * 31)


def test_request_body_limit_defaults_to_64_kib_and_is_configurable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MAX_REQUEST_BODY_BYTES", raising=False)
    assert make().max_request_body_bytes == 65536

    monkeypatch.setenv("MAX_REQUEST_BODY_BYTES", "131072")
    assert make().max_request_body_bytes == 131072


def test_request_body_limit_has_a_safe_minimum() -> None:
    with pytest.raises(ValidationError):
        make(max_request_body_bytes=1023)


def test_required_settings_have_no_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ROOM_NAME", "OFFICE_TIMEZONE", "SLOT_MINUTES", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


# --- MRB-SEC-08: numeric ceilings --------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("max_booking_duration_hours", 87_600_000),
        ("max_advance_days", 36_500),
        ("session_hours", 168),
        ("login_rate_window_seconds", 86_400),
    ],
)
def test_numeric_ceilings_accept_the_limit_and_reject_one_more(field: str, limit: int) -> None:
    assert getattr(make(**{field: limit}), field) == limit

    with pytest.raises(ValidationError, match=field):
        make(**{field: limit + 1})


def test_existing_defaults_are_unchanged() -> None:
    settings = make()

    assert settings.session_hours == 12
    assert settings.max_booking_duration_hours == 8
    assert settings.login_rate_window_seconds == 900
    assert settings.max_advance_days is None
    assert settings.max_booking_minutes is None


def test_policy_duration_may_equal_but_not_exceed_the_technical_maximum() -> None:
    assert make(max_booking_minutes=8 * 60).max_booking_minutes == 480  # exactly 8 hours

    with pytest.raises(ValidationError, match="longer than MAX_BOOKING_DURATION_HOURS allows"):
        make(max_booking_minutes=8 * 60 + 30)

    raised = make(max_booking_minutes=600, max_booking_duration_hours=10)
    assert raised.max_booking_minutes == 600  # fine once the technical maximum allows it


# --- MRB-SEC-08: CORS origins ---------------------------------------------------------------


@pytest.mark.parametrize(
    "origins",
    [
        "http://localhost:5173",
        "https://rooms.example.com",
        "https://rooms.example.com:8443",
        "http://127.0.0.1:5173,https://rooms.example.com",
        "http://[::1]:5173",
    ],
)
def test_exact_http_origins_are_accepted(origins: str) -> None:
    assert make(cors_origins=origins).cors_origins == origins.split(",")


@pytest.mark.parametrize(
    "origins",
    [
        "*",
        "null",
        "https://rooms.example.com/",  # trailing slash: browsers never send one
        "https://rooms.example.com/app",
        "https://rooms.example.com?x=1",
        "https://rooms.example.com#top",
        "https://user:pass@rooms.example.com",
        "ftp://rooms.example.com",
        "rooms.example.com",
        "https://",
        "https://rooms.example.com:99999",
        "http://localhost:5173,*",  # one bad entry spoils the list
        "http://localhost:5173,null",
    ],
)
def test_wildcards_and_non_origins_are_rejected(origins: str) -> None:
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        make(cors_origins=origins)


def test_a_rejected_origin_is_not_echoed_in_the_error() -> None:
    user, password = "user" + secrets.token_hex(4), "pw" + secrets.token_hex(8)
    bad = f"https://{user}:{password}@rooms.example.com"

    for origins in (bad, f"http://localhost:5173,{bad}"):
        with pytest.raises(ValidationError) as rejected:
            make(cors_origins=origins)
        message = str(rejected.value)
        assert user not in message
        assert password not in message
        assert "CORS_ORIGINS" in message  # the field and the guidance are still there
        assert "no user name, password" in message

    with pytest.raises(ValidationError, match="entry 2 is not an exact origin"):
        make(cors_origins=f"http://localhost:5173,{bad}")


def test_origins_are_normalised_the_way_browsers_send_them() -> None:
    settings = make(cors_origins="HTTP://LocalHost:5173,https://Rooms.Example.COM:8443")

    # Browsers send the Origin header with a lowercase scheme and host, and CORS
    # matching is exact, so the configured values must be in that form too.
    assert settings.cors_origins == ["http://localhost:5173", "https://rooms.example.com:8443"]


@pytest.mark.parametrize(
    ("configured", "canonical"),
    [
        # Default ports are dropped: browsers never include them in the Origin header.
        ("https://rooms.example.com:443", "https://rooms.example.com"),
        ("http://localhost:80", "http://localhost"),
        ("HTTPS://Rooms.Example.COM:443", "https://rooms.example.com"),
        # Any other port is kept, including the other scheme's default.
        ("https://rooms.example.com:8443", "https://rooms.example.com:8443"),
        ("http://localhost:5173", "http://localhost:5173"),
        ("http://localhost:443", "http://localhost:443"),
        ("https://rooms.example.com:80", "https://rooms.example.com:80"),
        # IPv6 loopback keeps its brackets, in the compressed form browsers send.
        ("http://[::1]:5173", "http://[::1]:5173"),
        ("http://[::1]:80", "http://[::1]"),
        ("https://[::1]", "https://[::1]"),
        ("http://[0:0:0:0:0:0:0:1]:8080", "http://[::1]:8080"),
        ("http://[2001:DB8::A]:8080", "http://[2001:db8::a]:8080"),
    ],
)
def test_origins_are_canonicalised_like_the_browser_origin_header(
    configured: str, canonical: str
) -> None:
    assert make(cors_origins=configured).cors_origins == [canonical]


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:",  # empty port: browsers never send this
        "http://[fe80::1%25eth0]:8080",  # IPv6 zone identifier
        "http://[::1",  # unclosed bracket
        "http://[not-an-address]:8080",
    ],
)
def test_malformed_host_and_port_forms_are_rejected(origin: str) -> None:
    with pytest.raises(ValidationError, match="is not an exact origin") as rejected:
        make(cors_origins=origin)
    assert origin not in str(rejected.value)


LABEL_63 = "a" * 63
HOST_253 = f"{LABEL_63}.{LABEL_63}.{LABEL_63}.{'a' * 61}"  # the longest DNS name


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost",
        "http://localhost:5173",
        "https://rooms.example.com",
        "https://my-rooms.example.com",
        "https://1rooms.example.com",  # a label may start with a digit
        "https://xn--bcher-kva.example",  # punycode
        f"https://{LABEL_63}.example",
        f"https://{HOST_253}",
        "http://127.0.0.1:5173",
        "http://10.0.0.5",
    ],
)
def test_valid_dns_names_and_dotted_quad_addresses_are_accepted(origin: str) -> None:
    assert make(cors_origins=origin).cors_origins == [origin]


@pytest.mark.parametrize(
    "origin",
    [
        "http://bad host",
        "http://bad_host",
        "http://bad_host.example.com",
        "http://-bad.example",
        "http://bad-.example",
        "http://rooms.-example.com",
        f"http://{'a' * 64}.example",  # label over 63 characters
        f"http://{HOST_253}a",  # hostname over 253 characters
        "http://example..com",  # empty label
        "http://example.com.",  # trailing dot
        "http://.example.com",
        # Numeric forms browsers rewrite to a different dotted-quad address.
        "http://127.1",
        "http://2130706433",
        "http://0x7f.0.0.1",
        "http://0177.0.0.1",
        "http://127.0.0.01",
        "http://1.2.3.256",
        "http://1.2.3.4.5",
        "http://example.123",  # a numeric last label makes the host IPv4
        "http://example.0x1f",
    ],
)
def test_invalid_hostnames_and_ambiguous_ipv4_forms_are_rejected(origin: str) -> None:
    with pytest.raises(ValidationError, match="is not an exact origin") as rejected:
        make(cors_origins=origin)
    assert origin not in str(rejected.value)


def test_non_ascii_origins_are_rejected() -> None:
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        make(cors_origins="https://bücher.example")  # browsers send the xn-- form


def test_cors_can_still_be_left_with_no_origins() -> None:
    assert make(cors_origins=",").cors_origins == []  # same-origin deployments


# --- MRB-SEC-08: trusted proxies --------------------------------------------------------------


@pytest.mark.parametrize("network", ["0.0.0.0/0", "::/0", "10.0.0.5,0.0.0.0/0"])
def test_catch_all_proxy_networks_are_rejected(network: str) -> None:
    with pytest.raises(ValidationError, match="would trust every client"):
        make(trusted_proxies=network)


def test_specific_proxies_and_private_ranges_are_accepted() -> None:
    settings = make(trusted_proxies="10.0.0.5,192.168.0.0/16,10.0.0.0/8,::1,fd00::/8")

    assert [str(network) for network in settings.trusted_proxies] == [
        "10.0.0.5/32",
        "192.168.0.0/16",
        "10.0.0.0/8",
        "::1/128",
        "fd00::/8",
    ]


# --- MRB-SEC-08: working days and office hours ---------------------------------------------


@pytest.mark.parametrize("value", [",", " , ,", []])
def test_an_explicitly_empty_working_days_list_is_rejected(value: object) -> None:
    with pytest.raises(ValidationError, match="lists no weekday"):
        make(working_days=value)


def test_unset_or_empty_working_days_still_means_every_day(monkeypatch: pytest.MonkeyPatch) -> None:
    assert make().working_days is None
    monkeypatch.setenv("WORKING_DAYS", "")  # an empty value counts as unset

    assert make().working_days is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"office_open": "08:00:00.500000", "office_close": "17:00"},
        {"office_open": "08:00", "office_close": "17:00:00.000001"},
        {"office_open": "08:00:30", "office_close": "17:00"},
        {"office_open": "08:00+03:00", "office_close": "17:00+03:00"},
    ],
    ids=["open-microseconds", "close-microseconds", "seconds", "utc-offset"],
)
def test_office_hours_must_be_whole_slot_times(overrides: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="OFFICE_"):
        make(**overrides)


@pytest.mark.parametrize(
    ("office_open", "office_close", "offending"),
    [("08:00", "17:00+03:00", "OFFICE_CLOSE"), ("08:00+03:00", "17:00", "OFFICE_OPEN")],
    ids=["offset-close", "offset-open"],
)
def test_a_mixed_plain_and_offset_pair_is_a_validation_error_not_a_crash(
    office_open: str, office_close: str, offending: str
) -> None:
    # Comparing a plain time with one that has a UTC offset raises TypeError; the
    # offset check must run first so this is a normal settings error.
    with pytest.raises(ValidationError, match=f"{offending} must be a plain HH:MM time"):
        make(office_open=office_open, office_close=office_close)


def test_whole_slot_office_hours_are_still_accepted() -> None:
    settings = make(office_open="08:00", office_close="17:30")

    assert (settings.office_open, settings.office_close) == (time(8, 0), time(17, 30))


# --- MRB-SEC-08: text settings -------------------------------------------------------------------


def test_timezone_room_name_and_database_url_are_stripped() -> None:
    settings = make(
        office_timezone="  Asia/Kuwait \t",
        room_name="  Classroom  ",
        database_url="  postgresql+asyncpg://u:p@localhost/db  ",
    )

    assert settings.office_timezone == "Asia/Kuwait"
    assert settings.tz.key == "Asia/Kuwait"
    assert settings.room_name == "Classroom"
    assert settings.database_url == "postgresql+asyncpg://u:p@localhost/db"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("room_name", "   "),
        ("database_url", ""),
        ("database_url", "  \t "),
        ("office_timezone", "   "),
    ],
)
def test_blank_text_settings_are_rejected(field: str, value: str) -> None:
    with pytest.raises(ValidationError, match=field):
        make(**{field: value})


# --- MRB-SEC-08: rejected values are never echoed -----------------------------------------


def test_rejected_secret_and_database_url_are_not_shown_in_errors() -> None:
    short_secret = "short-" + secrets.token_urlsafe(8)  # under the 32-character minimum
    with pytest.raises(ValidationError) as rejected_secret:
        make(login_throttle_hash_secret=short_secret)
    assert short_secret not in str(rejected_secret.value)
    assert "login_throttle_hash_secret" in str(rejected_secret.value)

    password = secrets.token_urlsafe(12)
    with pytest.raises(ValidationError) as rejected_other_field:
        make(database_url=f"postgresql+asyncpg://u:{password}@h/x?ssl=verify-full", slot_minutes=7)
    assert password not in str(rejected_other_field.value)


# --- MRB-SEC-10: SESSION_COOKIE_SECURE=false only for local http ---------------------------


@pytest.mark.parametrize(
    "origins",
    [
        "http://localhost:5173",  # the documented local-development setting
        "http://localhost",
        "http://127.0.0.1:5173",
        "http://127.0.0.2:8080",  # all of 127.0.0.0/8 is loopback
        "http://[::1]:5173",
        "http://[0:0:0:0:0:0:0:1]:5173",  # stored as [::1]
        "http://localhost:5173,http://127.0.0.1:5173,http://[::1]:5173",
    ],
)
def test_an_insecure_cookie_is_allowed_for_local_http_origins(origins: str) -> None:
    settings = make(session_cookie_secure=False, cors_origins=origins)

    assert settings.session_cookie_secure is False


@pytest.mark.parametrize(
    "origins",
    [
        "https://localhost:5173",  # https deserves the Secure flag
        "https://rooms.example.com",
        "http://rooms.example.com",
        "http://10.0.0.5:5173",  # a private address is still another machine
        "http://192.168.1.20",
        "http://0.0.0.0:5173",
        "http://localhost.example.com",
        "http://app.localhost:5173",  # only exactly localhost
        "http://128.0.0.1",
        "http://[::2]:5173",
        "http://localhost:5173,https://rooms.example.com",  # one non-local entry is enough
        ",",  # no origin at all
    ],
)
def test_an_insecure_cookie_is_refused_for_anything_else(origins: str) -> None:
    with pytest.raises(ValidationError, match="SESSION_COOKIE_SECURE=false is only for local"):
        make(session_cookie_secure=False, cors_origins=origins)


@pytest.mark.parametrize(
    "origins", ["https://rooms.example.com", "http://localhost:5173", "http://10.0.0.5", ","]
)
def test_a_secure_cookie_accepts_any_valid_origins(origins: str) -> None:
    assert make(session_cookie_secure=True, cors_origins=origins).session_cookie_secure is True


def test_the_insecure_cookie_error_does_not_echo_the_origins() -> None:
    with pytest.raises(ValidationError) as refused:
        make(session_cookie_secure=False, cors_origins="https://internal-name.example.com")

    assert "internal-name" not in str(refused.value)


def test_calendar_check_and_restore_default_to_hourly_checks_and_no_restoring() -> None:
    settings = make()
    assert settings.google_calendar_check_minutes == 60
    assert settings.google_calendar_restore_deleted is False


def test_calendar_checks_can_be_turned_off_and_are_bounded() -> None:
    assert make(google_calendar_check_minutes=0).google_calendar_check_minutes == 0
    for wrong in (-1, 10081):
        with pytest.raises(ValidationError):
            make(google_calendar_check_minutes=wrong)


def test_restoring_deleted_events_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_CALENDAR_RESTORE_DELETED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_CHECK_MINUTES", "15")
    settings = make()
    assert settings.google_calendar_restore_deleted is True
    assert settings.google_calendar_check_minutes == 15
