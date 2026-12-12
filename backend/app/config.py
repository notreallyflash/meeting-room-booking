"""Application settings, loaded from environment variables or the root .env file.

Booking rules marked optional are simply not enforced while unset. No company
policy is hardcoded here: values come from configuration only.
"""

import os
import re
from datetime import time
from email.utils import parseaddr
from functools import lru_cache
from ipaddress import IPv4Address, IPv4Network, IPv6Network, ip_address, ip_network
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends
from pydantic import Field, SecretStr, StringConstraints, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url

ROOT_DIR = Path(__file__).resolve().parents[2]


def _is_inside(path: Path, folder: Path) -> bool:
    """Whether path is in folder, however either is spelled.

    By name, and also by identity: whether a folder on the way up is the same folder
    on disk. Windows can name one folder many ways (an extended-length prefix, a
    network share, a short 8.3 name), and resolve() does not rewrite them all.
    """
    resolved = path.resolve()
    if resolved.is_relative_to(folder.resolve()):
        return True
    try:
        target = folder.stat()
    except OSError:
        return False
    for candidate in (resolved, *resolved.parents):
        try:
            if os.path.samestat(candidate.stat(), target):
                return True
        except OSError:
            continue
    return False


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MINUTES_PER_DAY = 24 * 60

# Upper limits that keep date and duration arithmetic inside what Python can
# represent. They are technical ceilings, not booking policy.
#
# A conservative technical ceiling of 87,600,000 hours (about 10,000 years): far
# beyond any intended booking length, and safely within timedelta's range (about
# 2.4e10 hours), so `timedelta(hours=...)` and `timedelta(minutes=... * 60)` cannot
# overflow at any allowed value.
MAX_BOOKING_DURATION_HOURS_LIMIT = 10_000 * 365 * 24  # 87,600,000
# 100 years. MAX_ADVANCE_DAYS is added to today's date, and date arithmetic
# overflows past 9999-12-31. At most 100 years keeps that addition valid for any
# "today" up to the year 9899, so it is not merely safe for the current date,
# while still being far beyond any realistic advance-booking policy.
MAX_ADVANCE_DAYS_LIMIT = 36_500
# Approved maximum session lifetime: one week (the default stays 12 hours).
MAX_SESSION_HOURS = 168
# Login throttling must stay temporary: a window over a day is close to a
# lockout, and very large values overflow timedelta.
MAX_LOGIN_RATE_WINDOW_SECONDS = 86_400
# Headers CLIENT_IP_HEADER may name: set and overwritten by the hosting edge on every
# public request. X-Forwarded-For is deliberately absent (a client can add entries).
CLIENT_IP_HEADERS = frozenset({"cf-connecting-ip"})
# A verification link is a credential in an inbox; it should not live for days.
MAX_REGISTRATION_LINK_MINUTES = 24 * 60
# Brevo refuses a sender name longer than this (its API reference: sender.name).
BREVO_SENDER_NAME_MAX_LENGTH = 70


# An optional setting that, when given, is trimmed and must not be empty.
OptionalText = Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1)]


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


# One DNS label: letters, digits and interior hyphens, 1 to 63 characters.
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# A final label that browsers read as a number, which makes the whole host IPv4.
_NUMERIC_LABEL = re.compile(r"[0-9]+|0x[0-9a-f]*")


def _is_valid_host(host: str) -> bool:
    """True for a dotted-quad IPv4 address or a DNS name, given lowercase and unbracketed.

    Browsers treat a host whose last label is a number as IPv4 and rewrite shorthand
    forms (127.1, 2130706433, 0x7f.0.0.1 and 0177.0.0.1 all become 127.0.0.1), so
    such a host is accepted only in the plain dotted-quad form they send. Any other
    host must be a DNS name: labels of letters, digits and interior hyphens, at most
    63 characters each and 253 in all, which includes localhost and xn-- punycode.
    """
    labels = host.split(".")
    if _NUMERIC_LABEL.fullmatch(labels[-1]):
        try:
            return str(IPv4Address(host)) == host
        except ValueError:
            return False
    return len(host) <= 253 and all(_DNS_LABEL.fullmatch(label) for label in labels)


def _is_local_http_origin(origin: str) -> bool:
    """True for a canonical http origin on this machine: localhost or a loopback address."""
    parts = urlsplit(origin)
    host = parts.hostname or ""
    if parts.scheme != "http":
        return False
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback  # 127.0.0.0/8 and ::1
    except ValueError:
        return False


def _is_local_host(host: str | None) -> bool:
    """True when a database host is this machine: unset (local socket), localhost or loopback."""
    if host is None or host.lower() == "localhost":
        return True
    try:
        return ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def _canonical_origin(origin: str) -> str | None:
    """The origin as browsers serialize the Origin header, or None if it is not one.

    Accepts exactly scheme://host[:port] with http or https. CORS matching is an
    exact string comparison, so the result is written the way browsers send it:
    lowercase scheme and host, no default port (80 for http, 443 for https), and an
    IPv6 address in brackets in its compressed lowercase form. Non-ASCII hosts are
    refused rather than guessed at: browsers send internationalized names in their
    xn-- (punycode) form. IPv6 zone identifiers (%...) are refused: browsers never
    send them.
    """
    if not origin.isascii():
        return None
    try:
        parts = urlsplit(origin)  # also rejects a bracketed host that is not an IP address
        port = parts.port  # raises ValueError for an invalid port
    except ValueError:
        return None
    host = parts.hostname  # lowercased, without IPv6 brackets
    if not (
        parts.scheme in ("http", "https")
        and host
        and "%" not in host
        and parts.username is None
        and parts.password is None
        and parts.path == ""
        and parts.query == ""
        and parts.fragment == ""
        and not parts.netloc.endswith(":")  # an empty port
        # Nothing else in the string: it is exactly scheme://netloc.
        and origin.lower() == f"{parts.scheme}://{parts.netloc.lower()}"
    ):
        return None
    if ":" in host:  # an IPv6 address (urlsplit has already checked it)
        host = f"[{ip_address(host).compressed}]"
    elif not _is_valid_host(host):
        return None
    default_port = 80 if parts.scheme == "http" else 443
    if port is None or port == default_port:
        return f"{parts.scheme}://{host}"
    return f"{parts.scheme}://{host}:{port}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "OFFICE_OPEN=" counts as unset
        extra="ignore",  # the .env file also holds Docker Compose variables
        # Never echo a rejected value in startup errors: it may be a secret, or a
        # database URL with its password. Errors still name the field and the rule.
        hide_input_in_errors=True,
    )

    # --- Infrastructure -------------------------------------------------
    database_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    test_database_url: str | None = None
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]

    # --- Authentication ---------------------------------------------------
    # How long a login lasts before the employee must sign in again.
    session_hours: int = Field(default=12, gt=0, le=MAX_SESSION_HOURS)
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
    login_rate_window_seconds: int = Field(default=900, gt=0, le=MAX_LOGIN_RATE_WINDOW_SECONDS)
    login_max_failures_per_account: int = Field(default=10, gt=0)
    login_max_failures_per_ip: int = Field(default=50, gt=0)
    # Argon2 checks running at once in each API process, and how many more may wait.
    login_hash_concurrency: int = Field(default=4, gt=0)
    login_hash_queue: int = Field(default=32, ge=0)
    # Reverse proxies whose X-Forwarded-For header is believed (IPs or CIDR ranges).
    # Empty: the header is ignored and the connecting address is the client.
    trusted_proxies: Annotated[list[IPv4Network | IPv6Network], NoDecode] = []
    # Opt-in: take the client's address from this one header, which the hosting edge
    # sets and overwrites on every public request (DEPLOYMENT.md, section 3). Only
    # "cf-connecting-ip" is accepted. Unset (the default): the connecting address,
    # or TRUSTED_PROXIES, as before. Never set it where requests can reach the app
    # without passing that edge: clients could then choose their own address.
    client_ip_header: str | None = None
    # Key for the HMAC that hides emails and addresses in login_throttles. Required to
    # run the API (checked at startup); must be the same for every API process that
    # shares the database. There is deliberately no default.
    login_throttle_hash_secret: SecretStr | None = Field(default=None, min_length=32)

    # --- Self-service registration with email verification (see README) ----
    # Off unless explicitly turned on. When on, every setting that
    # missing_registration_settings() checks must be set too, or the API will not start.
    registration_enabled: bool = False
    # Optional: only these email domains may register (exact match, comma-separated).
    # Unset: any valid address. No domain is assumed.
    registration_email_domains: Annotated[list[str] | None, NoDecode] = None
    # Key for the HMAC that signs verification links. Separate from the throttle key.
    registration_token_secret: SecretStr | None = Field(default=None, min_length=32)
    # How long a verification link stays valid.
    registration_link_minutes: int = Field(default=30, gt=0, le=MAX_REGISTRATION_LINK_MINUTES)
    # Registration requests per email address and per source IP, in each
    # LOGIN_RATE_WINDOW_SECONDS window. Every request may send an email.
    registration_max_per_email: int = Field(default=3, gt=0)
    registration_max_per_ip: int = Field(default=10, gt=0)
    # Where links in emails point: the frontend's public origin. Must also be in CORS_ORIGINS.
    app_base_url: str | None = None
    # Which service sends the emails. There is no fallback from one to the other.
    #   smtp:  SMTP with STARTTLS (e.g. smtp.gmail.com:587 with an app password), for
    #          local development; the default.
    #   brevo: Brevo's HTTPS email API, for hosts that block outgoing SMTP (Render Free).
    mail_provider: Literal["smtp", "brevo"] = "smtp"
    # Outgoing mail (SMTP with STARTTLS, e.g. smtp.gmail.com:587 with an app password).
    smtp_host: OptionalText = None
    smtp_port: int = Field(default=587, gt=0, le=65535)
    smtp_username: OptionalText = None
    smtp_password: SecretStr | None = None
    mail_from: OptionalText = None
    # Optional Reply-To address for every email (both providers); unset: none is sent.
    # Useful with Brevo, which replaces a free-mail sender (such as gmail.com) with an
    # address of its own, so that replies still reach a mailbox someone reads.
    mail_reply_to: OptionalText = None
    # Brevo transactional email API key (MAIL_PROVIDER=brevo only). A secret.
    brevo_api_key: SecretStr | None = Field(default=None, min_length=1)

    # --- Google Calendar sync (design G1.5; README, "Google Calendar") ----------
    # All three, or none. Unset (the default): nothing is sent to Google, and booking
    # responses say calendar_sync "disabled". Set: sync state is stored per booking
    # and retried by the background worker (app.calendar_sync).
    # The ID of the dedicated calendar, from its Google Calendar settings.
    google_calendar_id: OptionalText = None
    # Google's OAuth client file (type "Desktop app"). Must be outside the repository.
    google_oauth_client_file: Path | None = None
    # Written to the local .env by scripts/google_connect.py. A secret.
    google_oauth_refresh_token: SecretStr | None = Field(default=None, min_length=1)
    # F3: how long, after a create whose outcome is unknown, a cancelled booking's
    # deletion is checked again for an event Google committed late. A heuristic (Google
    # documents no maximum); see README, "Late events".
    google_calendar_verify_minutes: int = Field(default=15, ge=5, le=1440)
    # Events deleted by hand (F2). How often each upcoming confirmed booking's event is
    # checked to still exist (0: never; a re-sync still finds a deletion), and whether a
    # deleted event is restored under its own id. Restoring is off until it has been
    # verified against the real Google API (README, "Events deleted by hand").
    google_calendar_check_minutes: int = Field(default=60, ge=0, le=10080)
    google_calendar_restore_deleted: bool = False

    # --- Hosting --------------------------------------------------------
    # Folder holding the built frontend (frontend/dist). When set, the API also
    # serves the web app from the same origin; unset (local development with
    # Vite), it serves only /api/v1.
    frontend_dist_dir: Path | None = None
    # The interactive API documentation (/docs, /redoc, /openapi.json). On by
    # default for development; turn off on a public deployment.
    api_docs_enabled: bool = True
    # Strict-Transport-Security max-age, in seconds, sent with every response.
    # 0 (the default) sends no header: only set it where the site is served
    # exclusively over HTTPS, because browsers then refuse plain http for that long.
    hsts_seconds: int = Field(default=0, ge=0, le=63_072_000)

    # --- Required room settings -----------------------------------------
    room_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    office_timezone: str
    slot_minutes: int = Field(gt=0)

    # --- Technical limits (always enforced) --------------------------------
    # Longest single booking. A provisional technical safeguard so one booking
    # cannot hold the room indefinitely; it is not company policy and can be
    # changed here. MAX_BOOKING_MINUTES below is the (optional) policy limit.
    max_booking_duration_hours: int = Field(default=8, gt=0, le=MAX_BOOKING_DURATION_HOURS_LIMIT)

    # --- Optional booking rules (unset = not enforced) -------------------
    office_open: time | None = None
    office_close: time | None = None
    working_days: Annotated[list[str] | None, NoDecode] = None
    max_booking_minutes: int | None = Field(default=None, gt=0)
    max_advance_days: int | None = Field(default=None, gt=0, le=MAX_ADVANCE_DAYS_LIMIT)

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _asyncpg_driver(cls, value: str | None) -> str | None:
        # The engine is created at the first request that needs the database. With any
        # other scheme (postgresql:// as Neon prints it, postgres://) SQLAlchemy cannot
        # load a driver there, so the API would start, pass the liveness check, and
        # answer every database request (sign-in included) with 500. Refuse at start-up
        # instead; never echo the URL, which holds the password. Parsed the way the
        # engine parses it, so an unparsable URL (a bad port, say) is refused too.
        if value is None:
            return None
        try:
            drivername = make_url(value).drivername
        except Exception:  # the parser's message could include part of the URL
            drivername = None
        if drivername != "postgresql+asyncpg":
            raise ValueError(
                "the database URL must be a valid URL starting with postgresql+asyncpg:// "
                "(the driver this app uses); a URL copied from Neon starts with "
                "postgresql:// and needs its scheme changed and ?ssl=verify-full "
                "(DEPLOYMENT.md, section 4)"
            )
        return value

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _asyncpg_ssl_parameters(cls, value: str | None) -> str | None:
        # Hosted providers (Neon) hand out libpq-style URLs ending in
        # ?sslmode=require&channel_binding=require. SQLAlchemy passes query
        # parameters straight to asyncpg.connect(), which knows neither name, so the
        # first connection would fail. Refuse them here with the fix; never echo the
        # URL, which holds the password.
        if value is not None:
            query = urlsplit(value).query.lower()
            names = {part.split("=", 1)[0] for part in query.split("&") if part}
            if names & {"sslmode", "channel_binding"}:
                raise ValueError(
                    "the database URL uses libpq parameters (sslmode / channel_binding) "
                    "that asyncpg does not accept; use ?ssl=verify-full instead"
                )
        return value

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _remote_database_needs_verified_tls(cls, value: str | None) -> str | None:
        # Without an ssl parameter, asyncpg uses sslmode=prefer: it tries TLS, and when
        # that attempt fails for any reason before authentication (a wrong password,
        # database or role) it retries WITHOUT TLS. Neon then refuses with "connection is
        # insecure (try using 'sslmode=require')", which hides the real error. A query
        # that is lost (joined with & instead of ?, or percent-encoded) has the same
        # effect. So a database on another machine must get ssl=verify-full once parsed:
        # encryption, certificate and host name verification, and no plaintext retry.
        # Only this machine (local development, tests) may go without. Never echoes the URL.
        if value is None:
            return None
        url = make_url(value)  # parseable: checked by _asyncpg_driver above
        if not _is_local_host(url.host) and url.query.get("ssl") != "verify-full":
            raise ValueError(
                "a database on another machine needs ?ssl=verify-full at the end of the URL "
                "(after the database name, introduced by ?): without it asyncpg may connect "
                "without TLS (DEPLOYMENT.md, section 4)"
            )
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("cors_origins")
    @classmethod
    def _exact_origins(cls, value: list[str]) -> list[str]:
        # Credentials are allowed for these origins, so each must be one exact
        # origin: never "*" (Starlette would then echo any origin) or "null".
        # The message names the entry's position, not its value, which could
        # contain a user name or password.
        canonical = []
        for position, origin in enumerate(value, start=1):
            normalized = _canonical_origin(origin)
            if normalized is None:
                raise ValueError(
                    f"CORS_ORIGINS: entry {position} is not an exact origin; use "
                    "scheme://host[:port] with http or https, and no user name, password, "
                    "path, query or fragment (not * or null)"
                )
            canonical.append(normalized)
        return canonical

    @field_validator("registration_email_domains", mode="before")
    @classmethod
    def _parse_domains(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            domains = []
            for position, item in enumerate(value, start=1):
                domain = str(item).strip().lower().removeprefix("@")
                if "." not in domain or not _is_valid_host(domain):
                    raise ValueError(
                        f"REGISTRATION_EMAIL_DOMAINS: entry {position} is not a domain name"
                    )
                domains.append(domain)
            if not domains:
                raise ValueError(
                    "REGISTRATION_EMAIL_DOMAINS lists no domain; leave it unset to allow any"
                )
            return domains
        return value

    @field_validator("app_base_url")
    @classmethod
    def _base_url_is_an_origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _canonical_origin(value.strip())
        if normalized is None:
            raise ValueError(
                "APP_BASE_URL must be exactly scheme://host[:port] (http or https, no path)"
            )
        return normalized

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def _parse_proxies(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            try:
                networks = [ip_network(item, strict=False) for item in value]
            except ValueError as exc:
                raise ValueError(f"TRUSTED_PROXIES: {exc}") from exc
            for network in networks:
                if network.prefixlen == 0:
                    raise ValueError(
                        f"TRUSTED_PROXIES: {network} would trust every client's "
                        "X-Forwarded-For header; list the proxies' own addresses"
                    )
            return networks
        return value

    @field_validator("client_ip_header", mode="before")
    @classmethod
    def _known_client_ip_header(cls, value: object) -> object:
        # The message names the rule, never the configured value.
        if value is None:
            return None
        if isinstance(value, str) and value.strip().lower() in CLIENT_IP_HEADERS:
            return value.strip().lower()
        raise ValueError(
            "CLIENT_IP_HEADER must be cf-connecting-ip or unset; X-Forwarded-For and "
            "other headers are not accepted (DEPLOYMENT.md, section 3)"
        )

    @field_validator("working_days", mode="before")
    @classmethod
    def _split_working_days(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip().lower() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            unknown = [day for day in value if day not in WEEKDAYS]
            if unknown:
                raise ValueError(f"unknown weekday(s) {unknown}; use any of {list(WEEKDAYS)}")
            if not value:
                raise ValueError(
                    "WORKING_DAYS lists no weekday, so nothing could ever be booked; "
                    "list at least one, or leave it unset for every day"
                )
            return [day for day in WEEKDAYS if day in value]  # ordered, no duplicates
        return value

    @field_validator("office_timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        value = value.strip()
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
            hours = (("OFFICE_OPEN", self.office_open), ("OFFICE_CLOSE", self.office_close))
            # Checked first: comparing a time with an offset to one without raises TypeError.
            for name, value in hours:
                if value.tzinfo is not None:
                    raise ValueError(f"{name} must be a plain HH:MM time without a UTC offset")
            if self.office_close <= self.office_open:
                raise ValueError("OFFICE_CLOSE must be later than OFFICE_OPEN")
            for name, value in hours:
                if value.second or value.microsecond or _minutes(value) % self.slot_minutes:
                    raise ValueError(f"{name} must fall on a {self.slot_minutes}-minute boundary")
        if self.max_booking_minutes is not None and self.max_booking_minutes % self.slot_minutes:
            raise ValueError("MAX_BOOKING_MINUTES must be a multiple of SLOT_MINUTES")
        if (
            self.max_booking_minutes is not None
            and self.max_booking_minutes > self.max_booking_duration_hours * 60
        ):
            raise ValueError(
                "MAX_BOOKING_MINUTES is longer than MAX_BOOKING_DURATION_HOURS allows, so it "
                "would never apply; raise MAX_BOOKING_DURATION_HOURS if a longer policy is wanted"
            )
        if self.max_booking_duration_hours * 60 < self.slot_minutes:
            raise ValueError("MAX_BOOKING_DURATION_HOURS must allow at least one slot")
        return self

    @model_validator(mode="after")
    def _one_client_ip_source(self) -> Self:
        # Two ways of reading forwarded addresses at once would be ambiguous: refuse.
        if self.client_ip_header is not None and self.trusted_proxies:
            raise ValueError(
                "set CLIENT_IP_HEADER or TRUSTED_PROXIES, not both (DEPLOYMENT.md, section 3)"
            )
        return self

    @model_validator(mode="after")
    def _brevo_sender_name_fits(self) -> Self:
        # Brevo answers 400 to every message whose sender name is too long, so refuse to
        # start instead. The sender itself is never echoed. SMTP has no such limit.
        if self.mail_provider == "brevo" and self.mail_from is not None:
            name, _address = parseaddr(self.mail_from)
            if len(name) > BREVO_SENDER_NAME_MAX_LENGTH:
                raise ValueError(
                    "MAIL_FROM's display name must be at most "
                    f"{BREVO_SENDER_NAME_MAX_LENGTH} characters with MAIL_PROVIDER=brevo"
                )
        return self

    @model_validator(mode="after")
    def _insecure_cookie_only_for_local_http(self) -> Self:
        # SESSION_COOKIE_SECURE=false lets the session cookie travel over plain http.
        # That is only acceptable for development on this machine, so it is refused
        # unless the frontend is configured, and only on http loopback origins. The
        # message names the rule, not the configured values.
        if not self.session_cookie_secure and (
            not self.cors_origins or not all(map(_is_local_http_origin, self.cors_origins))
        ):
            raise ValueError(
                "SESSION_COOKIE_SECURE=false is only for local development over plain http: "
                "CORS_ORIGINS must list at least one origin, and every one must be http:// on "
                "localhost, 127.x.x.x or [::1]. Use SESSION_COOKIE_SECURE=true for anything else."
            )
        return self

    @model_validator(mode="after")
    def _registration_links_are_safe(self) -> Self:
        # Only checked when registration is on, so a half-filled template does not
        # break migrations or the seed script while it is off.
        if self.registration_enabled and self.app_base_url is not None:
            if self.app_base_url not in self.cors_origins:
                raise ValueError(
                    "APP_BASE_URL must also be listed in CORS_ORIGINS: the page that "
                    "finishes registration sends its request from that origin"
                )
            if self.app_base_url.startswith("http://") and not _is_local_http_origin(
                self.app_base_url
            ):
                raise ValueError(
                    "APP_BASE_URL may use http:// only on localhost or a loopback "
                    "address; verification links must otherwise use https://"
                )
        return self

    @field_validator("mail_from")
    @classmethod
    def _mail_from_has_an_address(cls, value: str | None) -> str | None:
        # "Name <address>" or a bare address; the message never echoes the value.
        if value is not None:
            _name, address = parseaddr(value)
            if address.count("@") != 1 or not all(address.split("@")):
                raise ValueError("MAIL_FROM must be an email address, optionally as Name <address>")
        return value

    @field_validator("mail_reply_to")
    @classmethod
    def _reply_to_is_one_address(cls, value: str | None) -> str | None:
        # A single bare address (no display name, no list). The value is never echoed.
        if value is not None:
            name, address = parseaddr(value)
            local, _, domain = address.partition("@")
            if (
                name
                or address != value
                or not value.isascii()
                or value.count("@") != 1
                or not local
                or "." not in domain
                or not _is_valid_host(domain.lower())
                or any(character in value for character in ' <>"(),;:[]\\')
            ):
                raise ValueError(
                    "MAIL_REPLY_TO must be a single email address, like name@example.com"
                )
        return value

    @field_validator("frontend_dist_dir")
    @classmethod
    def _dist_has_index(cls, value: Path | None) -> Path | None:
        # Checked at start-up, so a broken image fails its deploy instead of serving 404s.
        if value is not None:
            value = value.resolve()
            if not (value / "index.html").is_file():
                raise ValueError("FRONTEND_DIST_DIR must be a folder containing index.html")
        return value

    @model_validator(mode="after")
    def _google_calendar_is_complete_and_its_client_file_is_outside(self) -> Self:
        # The messages name the settings and the rule, never a value.
        given = (
            self.google_calendar_id,
            self.google_oauth_client_file,
            self.google_oauth_refresh_token,
        )
        if any(value is not None for value in given) and None in given:
            raise ValueError(
                "GOOGLE_CALENDAR_ID, GOOGLE_OAUTH_CLIENT_FILE and GOOGLE_OAUTH_REFRESH_TOKEN "
                "must be set together, or not at all"
            )
        client_file = self.google_oauth_client_file
        if client_file is not None and _is_inside(client_file, ROOT_DIR):
            raise ValueError(
                "GOOGLE_OAUTH_CLIENT_FILE must be outside the repository, so the OAuth "
                "client secret can never be committed"
            )
        return self

    @property
    def google_calendar_enabled(self) -> bool:
        return None not in (
            self.google_calendar_id,
            self.google_oauth_client_file,
            self.google_oauth_refresh_token,
        )

    def missing_registration_settings(self) -> list[str]:
        """Names of settings registration needs that are not set (empty when ready)."""
        required: dict[str, object] = {
            "REGISTRATION_TOKEN_SECRET": self.registration_token_secret,
            "APP_BASE_URL": self.app_base_url,
        }
        if self.mail_provider == "brevo":
            required["BREVO_API_KEY"] = self.brevo_api_key
        else:
            required["SMTP_HOST"] = self.smtp_host
            required["SMTP_USERNAME"] = self.smtp_username
            required["SMTP_PASSWORD"] = self.smtp_password
        required["MAIL_FROM"] = self.mail_from
        return [name for name, value in required.items() if value is None]

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.office_timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Route parameter type. Going through Depends lets tests supply fixed settings.
AppSettings = Annotated[Settings, Depends(get_settings)]
