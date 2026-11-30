"""Settings validation. Each test builds Settings directly, ignoring the .env file."""

import secrets
from datetime import time

import pytest
from pydantic import ValidationError

from app.config import Settings

REQUIRED = {
    "database_url": "postgresql+asyncpg://u:p@localhost/db",
    "room_name": "HQ Meeting Room",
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
