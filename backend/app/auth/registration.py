"""Self-service registration with email verification. Pure functions: no database.

No account exists until the owner of the address follows the link they were
emailed and chooses a password:

1. Someone asks to register a name and an email address. The answer is always
   the same, and an email is sent to that address: a link to finish if it has
   no account, or a short notice if it already has one.
2. The link carries a stateless token: the email, the name, the purpose and an
   expiry, signed with HMAC-SHA256 under REGISTRATION_TOKEN_SECRET. Nothing is
   stored until it is used.
3. Following the link and choosing a password creates the employee. That makes
   the link single-use: the email is then taken, so any later use is refused.

The emails never contain the name that was typed in, so a stranger cannot use
the form to put text of their choosing into someone else's inbox.
"""

import base64
import binascii
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.auth.password_login import normalize_email
from app.config import Settings, _is_valid_host

PRODUCT_NAME = "Meeting Room Booking"
PURPOSE = "register"
TOKEN_VERSION = b"mrb-register-v1"

FULL_NAME_MAX_LENGTH = 200
EMAIL_MAX_LENGTH = 254  # the longest address SMTP can carry
LOCAL_PART_MAX_LENGTH = 64
TOKEN_MAX_LENGTH = 2048

# Deliberately conservative: plain ASCII addresses as companies issue them.
_LOCAL_PART = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class InvalidLink(Exception):
    """The link is malformed, tampered with, expired or for something else."""


class ExpiredLink(InvalidLink):
    """A genuine link (valid signature, registration purpose) whose time has passed.

    Only raised after the signature has been verified, so telling the holder "expired"
    reveals nothing they could not read from the link itself.
    """


def clean_email(value: str) -> str:
    """The address normalised as login normalises it, or ValueError if it is not one."""
    email = normalize_email(value)
    if not email.isascii() or len(email) > EMAIL_MAX_LENGTH or email.count("@") != 1:
        raise ValueError("Enter a valid email address.")
    local, domain = email.split("@")
    if (
        not local
        or len(local) > LOCAL_PART_MAX_LENGTH
        or not _LOCAL_PART.fullmatch(local)
        or "." not in domain
        or not _is_valid_host(domain)
        or domain.replace(".", "").isdigit()  # an IP address, not a mail domain
    ):
        raise ValueError("Enter a valid email address.")
    return email


def clean_full_name(value: str) -> str:
    """The name with surrounding and repeated spaces removed, or ValueError."""
    name = " ".join(value.split())
    if _CONTROL.search(value.replace("\t", " ")) or not 1 <= len(name) <= FULL_NAME_MAX_LENGTH:
        raise ValueError(f"Enter your full name (at most {FULL_NAME_MAX_LENGTH} characters).")
    return name


def domain_allowed(email: str, settings: Settings) -> bool:
    allowed = settings.registration_email_domains
    return allowed is None or email.rsplit("@", 1)[1] in allowed


@dataclass(frozen=True)
class Registration:
    email: str
    full_name: str


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _signature(payload: str, settings: Settings) -> bytes:
    secret = settings.registration_token_secret
    if secret is None:
        raise RuntimeError("REGISTRATION_TOKEN_SECRET is not set")
    message = TOKEN_VERSION + b"." + payload.encode("ascii")
    return hmac.new(secret.get_secret_value().encode(), message, hashlib.sha256).digest()


def make_token(registration: Registration, settings: Settings, now: datetime) -> str:
    expires = now + timedelta(minutes=settings.registration_link_minutes)
    body = {
        "p": PURPOSE,
        "e": registration.email,
        "n": registration.full_name,
        "x": int(expires.timestamp()),
    }
    payload = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    return f"{payload}.{_b64(_signature(payload, settings))}"


def read_token(token: str, settings: Settings, now: datetime) -> Registration:
    """The registration a token carries, or InvalidLink. The signature is checked first."""
    if len(token) > TOKEN_MAX_LENGTH or token.count(".") != 1:
        raise InvalidLink
    payload, signature = token.split(".")
    try:
        given = _unb64(signature)
    except (binascii.Error, ValueError) as exc:
        raise InvalidLink from exc
    if not hmac.compare_digest(given, _signature(payload, settings)):
        raise InvalidLink
    try:
        body = json.loads(_unb64(payload))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise InvalidLink from exc
    if not isinstance(body, dict) or body.get("p") != PURPOSE:
        raise InvalidLink
    expires, email, name = body.get("x"), body.get("e"), body.get("n")
    if not isinstance(expires, int) or not isinstance(email, str) or not isinstance(name, str):
        raise InvalidLink
    if now.timestamp() >= expires:
        raise ExpiredLink
    try:
        return Registration(email=clean_email(email), full_name=clean_full_name(name))
    except ValueError as exc:
        raise InvalidLink from exc


# --- Emails -----------------------------------------------------------------------


def finish_email(link: str, settings: Settings) -> tuple[str, str]:
    minutes = settings.registration_link_minutes
    subject = f"Finish creating your {PRODUCT_NAME} account"
    body = (
        f"Someone asked to create a {PRODUCT_NAME} account for this email address.\n\n"
        f"To finish, open this link within {minutes} minutes and choose a password:\n\n"
        f"{link}\n\n"
        "The link works once. If you did not ask for this, ignore this email: "
        "no account is created unless the link is used.\n"
    )
    return subject, body


def existing_account_email(settings: Settings) -> tuple[str, str]:
    subject = f"Your {PRODUCT_NAME} account"
    body = (
        f"Someone asked to create a {PRODUCT_NAME} account for this email address, "
        "but an account already exists for it, so nothing was changed.\n\n"
        f"If this was you, sign in at {settings.app_base_url}/login. If you no longer know "
        "your password, ask your administrator to reset it.\n\n"
        "If you did not ask for this, you can ignore this email.\n"
    )
    return subject, body
