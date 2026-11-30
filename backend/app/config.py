"""Application settings, loaded from environment variables or the root .env file.

Booking rules marked optional are simply not enforced while unset. No company
policy is hardcoded here: values come from configuration only.
"""

from datetime import time
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path
from typing import Annotated, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MINUTES_PER_DAY = 24 * 60


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "OFFICE_OPEN=" counts as unset
        extra="ignore",  # the .env file also holds Docker Compose variables
    )

    # --- Infrastructure -------------------------------------------------
    database_url: str
    test_database_url: str | None = None
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    # --- Authentication ---------------------------------------------------
    # How long a login lasts before the employee must sign in again.
    session_hours: int = Field(default=12, gt=0)
    # Send the session cookie over HTTPS only. Turn off only for plain-HTTP local development.
    session_cookie_secure: bool = True

    # --- Request size ------------------------------------------------------
    # Largest request body accepted, in bytes. The biggest legitimate body (a booking
    # with a 2000-character description) is under 13 KiB even fully JSON-escaped, so
    # 64 KiB leaves ample room while keeping per-request memory small. The minimum
    # keeps a typo from breaking login.
    max_request_body_bytes: int = Field(default=64 * 1024, ge=1024)

    # --- Login protection (technical defaults; see README "Login protection") ---
    # Failed sign-ins allowed per window, counted separately for the source IP and
    # for the email address tried. Counters are shared through the database.
    login_rate_window_seconds: int = Field(default=900, gt=0)
    login_max_failures_per_account: int = Field(default=10, gt=0)
    login_max_failures_per_ip: int = Field(default=50, gt=0)
    # Argon2 checks running at once in each API process, and how many more may wait.
    login_hash_concurrency: int = Field(default=4, gt=0)
    login_hash_queue: int = Field(default=32, ge=0)
    # Reverse proxies whose X-Forwarded-For header is believed (IPs or CIDR ranges).
    # Empty: the header is ignored and the connecting address is the client.
    trusted_proxies: Annotated[list[IPv4Network | IPv6Network], NoDecode] = []
    # Key for the HMAC that hides emails and addresses in login_throttles. Required to
    # run the API (checked at startup); must be the same for every API process that
    # shares the database. There is deliberately no default.
    login_throttle_hash_secret: SecretStr | None = Field(default=None, min_length=32)

    # --- Required room settings -----------------------------------------
    room_name: str = Field(min_length=1)
    office_timezone: str
    slot_minutes: int = Field(gt=0)

    # --- Technical limits (always enforced) --------------------------------
    # Longest single booking. A provisional technical safeguard so one booking
    # cannot hold the room indefinitely; it is not company policy and can be
    # changed here. MAX_BOOKING_MINUTES below is the (optional) policy limit.
    max_booking_duration_hours: int = Field(default=8, gt=0)

    # --- Optional booking rules (unset = not enforced) -------------------
    office_open: time | None = None
    office_close: time | None = None
    working_days: Annotated[list[str] | None, NoDecode] = None
    max_booking_minutes: int | None = Field(default=None, gt=0)
    max_advance_days: int | None = Field(default=None, gt=0)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def _parse_proxies(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            try:
                return [ip_network(item, strict=False) for item in value]
            except ValueError as exc:
                raise ValueError(f"TRUSTED_PROXIES: {exc}") from exc
        return value

    @field_validator("working_days", mode="before")
    @classmethod
    def _split_working_days(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip().lower() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            unknown = [day for day in value if day not in WEEKDAYS]
            if unknown:
                raise ValueError(f"unknown weekday(s) {unknown}; use any of {list(WEEKDAYS)}")
            return [day for day in WEEKDAYS if day in value]  # ordered, no duplicates
        return value

    @field_validator("office_timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}") from exc
        return value

    @field_validator("slot_minutes")
    @classmethod
    def _slot_divides_day(cls, value: int) -> int:
        if MINUTES_PER_DAY % value != 0:
            raise ValueError("SLOT_MINUTES must divide a 24-hour day evenly (e.g. 15, 30, 60)")
        return value

    @model_validator(mode="after")
    def _rules_are_consistent(self) -> Self:
        if (self.office_open is None) != (self.office_close is None):
            raise ValueError("set both OFFICE_OPEN and OFFICE_CLOSE, or neither")
        if self.office_open is not None and self.office_close is not None:
            if self.office_close <= self.office_open:
                raise ValueError("OFFICE_CLOSE must be later than OFFICE_OPEN")
            for name, value in (
                ("OFFICE_OPEN", self.office_open),
                ("OFFICE_CLOSE", self.office_close),
            ):
                if value.second or _minutes(value) % self.slot_minutes != 0:
                    raise ValueError(f"{name} must fall on a {self.slot_minutes}-minute boundary")
        if self.max_booking_minutes is not None and self.max_booking_minutes % self.slot_minutes:
            raise ValueError("MAX_BOOKING_MINUTES must be a multiple of SLOT_MINUTES")
        if self.max_booking_duration_hours * 60 < self.slot_minutes:
            raise ValueError("MAX_BOOKING_DURATION_HOURS must allow at least one slot")
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.office_timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Route parameter type. Going through Depends lets tests supply fixed settings.
AppSettings = Annotated[Settings, Depends(get_settings)]
