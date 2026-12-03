"""Self-service registration with email verification (see app/auth/registration.py).

POST /auth/register answers the same way whatever happens to the address, so it
never reveals whether an account exists: the decision about what to email is
made only after the answer has been sent.
"""

import logging
import re
import smtplib
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.validators import NoNul
from app.auth import password_login, throttle
from app.auth.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, hash_password
from app.auth.registration import (
    EMAIL_MAX_LENGTH,
    FULL_NAME_MAX_LENGTH,
    TOKEN_MAX_LENGTH,
    ExpiredLink,
    InvalidLink,
    Registration,
    clean_email,
    clean_full_name,
    domain_allowed,
    existing_account_email,
    finish_email,
    make_token,
    read_token,
)
from app.config import AppSettings
from app.db import DbSession
from app.mail import AppMailer, MailApiError, Mailer
from app.models import Employee

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["registration"])

REQUESTED = (
    "If this email address can be registered, we have sent a link to it to finish "
    "creating the account. Check your inbox; the link expires soon."
)
CREATED = "Your account is ready. You can now sign in."
LINK_INVALID = (
    "This link has expired, was already used or is not valid. Start again to get a new link."
)
# Only for a link whose signature checks out: its holder learns nothing new from it.
LINK_EXPIRED = "This link has expired. Request a new link to finish creating your account."


class RegistrationStatus(BaseModel):
    enabled: bool


class RegisterRequest(BaseModel):
    # Unknown fields (is_active, role, id, password ...) are refused, not ignored.
    model_config = ConfigDict(extra="forbid")

    full_name: Annotated[
        str, Field(max_length=FULL_NAME_MAX_LENGTH * 2), NoNul, AfterValidator(clean_full_name)
    ]
    email: Annotated[
        str, Field(max_length=EMAIL_MAX_LENGTH + 64), NoNul, AfterValidator(clean_email)
    ]


class CompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, Field(min_length=1, max_length=TOKEN_MAX_LENGTH), NoNul]
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)


class Message(BaseModel):
    detail: str


def require_registration(settings: AppSettings) -> None:
    """While registration is off, its endpoints answer 404 before the body is even checked."""
    if not settings.registration_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


RegistrationOn = [Depends(require_registration)]


@router.get("/registration")
async def registration_status(settings: AppSettings) -> RegistrationStatus:
    """Whether the sign-up page should be offered. Public."""
    return RegistrationStatus(enabled=settings.registration_enabled)


SMTP_REASON_MAX_LENGTH = 300
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_ADDRESS = re.compile(r"[^\s<>()\[\]\"',;:]+@[^\s<>()\[\]\"',;:]+")
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://([^/\s?#]+)\S*", re.IGNORECASE)
# Long runs of token-like characters: a signed link token, a password or a message ID.
_TOKEN_LIKE = re.compile(r"[A-Za-z0-9_\-.=+/]{24,}")


def smtp_reason(error: bytes | str) -> str:
    """The server's reason for refusing mail, safe to log.

    Control characters and line breaks are removed; email addresses, links (all but
    their host name) and long token-like strings are replaced; the result is capped.
    """
    text = error.decode("utf-8", errors="replace") if isinstance(error, bytes) else str(error)
    text = _CONTROL_CHARACTERS.sub(" ", text)
    text = _ADDRESS.sub("[address]", text)
    text = _URL.sub(lambda match: f"[link {match.group(1)}]", text)
    text = _TOKEN_LIKE.sub("[redacted]", text)
    text = " ".join(text.split())
    if len(text) > SMTP_REASON_MAX_LENGTH:
        text = text[: SMTP_REASON_MAX_LENGTH - 1] + "…"
    return text


async def _send(mailer: Mailer, to: str, subject: str, body: str) -> None:
    """Runs after the response. A failure is logged without the address or the message.

    For a refusal by the mail server, its reply code and a cleaned-up reason are logged
    (see smtp_reason), and for the email API also its error code; for anything else
    (network errors and timeouts included), only the kind of error, as its text could
    contain anything. Nothing is retried, and there is no fallback to another provider.
    """
    try:
        await mailer.send(to, subject, body)
    except MailApiError as exc:  # the HTTPS email API (Brevo) refused the message
        # Brevo's error code on its own (e.g. invalid_parameter), then its cleaned message.
        logger.warning(
            "Registration email could not be sent (%s %s code=%s: %s)",
            type(exc).__name__,
            exc.status,
            smtp_reason(exc.code) if exc.code else "unknown",
            smtp_reason(exc.reason),
        )
    except smtplib.SMTPResponseException as exc:  # includes SMTPDataError
        logger.warning(
            "Registration email could not be sent (%s %s: %s)",
            type(exc).__name__,
            exc.smtp_code,
            smtp_reason(exc.smtp_error),
        )
    except Exception as exc:  # nothing can be reported to the requester any more
        logger.warning("Registration email could not be sent (%s)", type(exc).__name__)


@router.post(
    "/register",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=RegistrationOn,
    responses={status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Too many requests"}},
)
async def register(
    body: RegisterRequest,
    request: Request,
    background: BackgroundTasks,
    db: DbSession,
    settings: AppSettings,
    mailer: AppMailer,
) -> Message:
    """Ask for an account. The answer is identical whether or not the address has one."""
    if not domain_allowed(body.email, settings):
        allowed = ", ".join(settings.registration_email_domains or [])
        raise HTTPException(422, f"Use an email address at {allowed}.")

    ip = throttle.resolve_client_ip(request, settings)
    retry_after = await throttle.reserve_registration(db, settings, ip=ip, email=body.email)
    await db.commit()
    if retry_after is not None:
        # Same answer for every address: counted before the account is looked up.
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many registration requests. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    exists = await db.scalar(select(Employee.id).where(Employee.email == body.email)) is not None
    await db.rollback()
    if exists:
        # Active or deactivated: either way registration changes nothing.
        subject, text = existing_account_email(settings)
    else:
        token = make_token(Registration(body.email, body.full_name), settings, datetime.now(UTC))
        # The token goes in the fragment (#...), which browsers never send to a server,
        # so it stays out of access logs and Referer headers.
        subject, text = finish_email(f"{settings.app_base_url}/register/complete#{token}", settings)
    background.add_task(_send, mailer, body.email, subject, text)
    return Message(detail=REQUESTED)


@router.post(
    "/register/complete",
    status_code=status.HTTP_201_CREATED,
    dependencies=RegistrationOn,
    responses={
        status.HTTP_400_BAD_REQUEST: {"description": "Used, tampered or invalid link"},
        status.HTTP_410_GONE: {"description": "Genuine link whose time has passed"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Too many sign-ins in progress"},
    },
)
async def complete_registration(
    body: CompleteRequest, db: DbSession, settings: AppSettings
) -> Message:
    """Create the account from a valid link. Does not sign in: the employee signs in next."""
    try:
        registration = read_token(body.token, settings, datetime.now(UTC))
    except ExpiredLink:
        # Checked before the account lookup, so it never says whether the link was used.
        raise HTTPException(status.HTTP_410_GONE, LINK_EXPIRED) from None
    except InvalidLink:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_INVALID) from None

    # Already used (or the address got an account another way): refuse before hashing.
    if await db.scalar(select(Employee.id).where(Employee.email == registration.email)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_INVALID)
    await db.rollback()  # hold no connection while hashing

    gate = password_login.hash_gate(settings.login_hash_concurrency, settings.login_hash_queue)
    try:
        password_hash = await gate.run(hash_password, body.password)
    except password_login.HashingBusy:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The server is busy. Please try again in a moment.",
            headers={"Retry-After": "1"},
        ) from None

    # Only these three fields are set: a new account is always an ordinary,
    # active employee, and nothing in the request can change that.
    db.add(
        Employee(
            full_name=registration.full_name,
            email=registration.email,
            password_hash=password_hash,
        )
    )
    try:
        await db.commit()
    except IntegrityError:
        # Two uses of one link at the same moment: the unique email lets one through.
        await db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_INVALID) from None
    return Message(detail=CREATED)
