"""Self-service registration with email verification.

No real email is sent: get_mailer is replaced by a recorder for these tests.
"""

import asyncio
import logging
import re
import smtplib
import ssl
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import main
from app.api.registration import (
    CREATED,
    LINK_EXPIRED,
    LINK_INVALID,
    REQUESTED,
    SMTP_REASON_MAX_LENGTH,
    smtp_reason,
)
from app.auth import throttle
from app.auth.registration import Registration, make_token
from app.config import Settings
from app.mail import SmtpMailer, get_mailer
from app.main import app
from app.models import Employee
from tests.conftest import TEST_PASSWORD, EmployeeFactory, SettingsSetter, make_settings

REGISTER = "/api/v1/auth/register"
COMPLETE = "/api/v1/auth/register/complete"
STATUS = "/api/v1/auth/registration"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"

BASE_URL = "https://rooms.example.test"
NEW_PASSWORD = "a-brand-new-passphrase"
REGISTRATION = {
    "registration_enabled": True,
    "registration_token_secret": "registration-test-secret-0123456789abcdef",
    "app_base_url": BASE_URL,
    "cors_origins": [BASE_URL],
    "smtp_host": "smtp.example.test",
    "smtp_username": "sender@example.test",
    "smtp_password": "not-a-real-app-password",
    "mail_from": "Meeting Room Booking <sender@example.test>",
}
LINK = re.compile(re.escape(f"{BASE_URL}/register/complete#") + r"(\S+)")


@dataclass
class Sent:
    to: str
    subject: str
    body: str


class RecordingMailer:
    def __init__(self) -> None:
        self.sent: list[Sent] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append(Sent(to, subject, body))

    def link_token(self, index: int = -1) -> str:
        match = LINK.search(self.sent[index].body)
        assert match, "no registration link in the email"
        return match.group(1)


@pytest.fixture
def mailer() -> Iterator[RecordingMailer]:
    recorder = RecordingMailer()
    app.dependency_overrides[get_mailer] = lambda: recorder
    yield recorder
    app.dependency_overrides.pop(get_mailer, None)


@pytest.fixture
def enabled(use_settings: SettingsSetter) -> Callable[..., object]:
    """Registration on, with complete (fake) mail settings; extra overrides allowed."""

    def apply(**overrides: object):
        return use_settings(**{**REGISTRATION, **overrides})

    apply()
    return apply


ClientFrom = Callable[..., AsyncClient]


@pytest.fixture
async def client_from(client: AsyncClient) -> AsyncIterator[ClientFrom]:
    """Clients connecting from a chosen address (the `client` fixture wires up the DB)."""
    opened: list[AsyncClient] = []

    def make(ip: str, headers: dict[str, str] | None = None) -> AsyncClient:
        http = AsyncClient(
            transport=ASGITransport(app=app, client=(ip, 50000)),
            base_url="https://t",
            headers=headers,
        )
        opened.append(http)
        return http

    yield make
    for http in opened:
        await http.aclose()


def ask(name: str = "Sara Supervisor", email: str = "sara@example.com") -> dict[str, str]:
    return {"full_name": name, "email": email}


async def employee_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Employee)) or 0


async def stored(db: AsyncSession, email: str) -> Employee | None:
    return await db.scalar(
        select(Employee).where(Employee.email == email).execution_options(populate_existing=True)
    )


# --- Off by default ------------------------------------------------------------------


async def test_registration_is_off_by_default(client: AsyncClient, mailer: RecordingMailer) -> None:
    assert (await client.get(STATUS)).json() == {"enabled": False}
    # The endpoints do not exist: 404 even for a body that would not validate.
    assert (await client.post(REGISTER, json=ask())).status_code == 404
    assert (await client.post(REGISTER, json={"nonsense": True})).status_code == 404
    assert (await client.post(COMPLETE, json={"token": "x", "password": "y"})).status_code == 404
    assert mailer.sent == []


async def test_status_reports_when_registration_is_on(client: AsyncClient, enabled: object) -> None:
    assert (await client.get(STATUS)).json() == {"enabled": True}


# --- Requesting an account -------------------------------------------------------------


async def test_a_new_address_gets_a_link_and_no_account_exists_yet(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    response = await client.post(REGISTER, json=ask(email="  Sara@Example.COM "))

    assert response.status_code == 202
    assert response.json() == {"detail": REQUESTED}
    (mail,) = mailer.sent
    assert mail.to == "sara@example.com"  # normalised as login normalises it
    assert mail.subject == "Finish creating your Meeting Room Booking account"
    assert mailer.link_token()  # the link points at APP_BASE_URL, token in the fragment
    assert "Sara Supervisor" not in mail.body  # typed-in text never reaches the inbox
    assert await employee_count(db) == 0  # nothing is created before verification


async def test_following_the_link_creates_an_ordinary_employee_who_can_sign_in(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    await client.post(REGISTER, json=ask(name="  Sara   Supervisor ", email="Sara@example.com"))

    response = await client.post(
        COMPLETE, json={"token": mailer.link_token(), "password": NEW_PASSWORD}
    )

    assert response.status_code == 201
    assert response.json() == {"detail": CREATED}
    assert "mrb_session" not in response.cookies  # not signed in automatically
    employee = await stored(db, "sara@example.com")
    assert employee is not None
    assert employee.full_name == "Sara Supervisor"
    assert employee.is_active
    assert employee.role == "employee"  # never an Office Administrator (migration 0012)
    assert employee.password_hash.startswith("$argon2id$")
    assert NEW_PASSWORD not in employee.password_hash

    login = await client.post(LOGIN, json={"email": "sara@example.com", "password": NEW_PASSWORD})
    assert login.status_code == 200
    assert (await client.get(ME)).json()["full_name"] == "Sara Supervisor"
    wrong = await client.post(
        LOGIN, json={"email": "sara@example.com", "password": "wrong-password-1"}
    )
    assert wrong.status_code == 401


async def test_an_existing_address_gets_the_same_answer_and_only_a_notice(
    client: AsyncClient,
    enabled: object,
    mailer: RecordingMailer,
    make_employee: EmployeeFactory,
    db: AsyncSession,
) -> None:
    existing = await make_employee(email="layla@example.com", full_name="Layla Test")
    before = (existing.full_name, existing.password_hash, existing.is_active)

    new = await client.post(REGISTER, json=ask(email="someone.new@example.com"))
    taken = await client.post(REGISTER, json=ask(name="Impostor", email="LAYLA@example.com"))

    assert (taken.status_code, taken.json()) == (new.status_code, new.json())  # indistinguishable
    notice = mailer.sent[-1]
    assert notice.to == "layla@example.com"
    assert notice.subject == "Your Meeting Room Booking account"
    assert "/register/complete" not in notice.body  # no way to take the account over
    after = await stored(db, "layla@example.com")
    assert after is not None
    assert (after.full_name, after.password_hash, after.is_active) == before
    # The real owner still signs in as before.
    ok = await client.post(LOGIN, json={"email": "layla@example.com", "password": TEST_PASSWORD})
    assert ok.status_code == 200


async def test_a_deactivated_account_is_never_reactivated_by_registering(
    client: AsyncClient,
    enabled: object,
    mailer: RecordingMailer,
    make_employee: EmployeeFactory,
    db: AsyncSession,
) -> None:
    await make_employee(email="gone@example.com", is_active=False)

    response = await client.post(REGISTER, json=ask(email="gone@example.com"))

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    assert "/register/complete" not in mailer.sent[-1].body
    employee = await stored(db, "gone@example.com")
    assert employee is not None and not employee.is_active


@pytest.mark.parametrize(
    "email",
    [
        "not-an-email",
        "a@b",
        "a@@example.com",
        "a..b@example.com",
        ".a@example.com",
        "a b@example.com",
        "user@127.0.0.1",
        "üser@example.com",
        "user@-example.com",
        f"{'a' * 65}@example.com",
    ],
)
async def test_invalid_email_addresses_are_rejected(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, email: str
) -> None:
    response = await client.post(REGISTER, json=ask(email=email))

    assert response.status_code == 422
    assert mailer.sent == []


@pytest.mark.parametrize("name", ["", "   ", "Line\nbreak", "Null\x00byte", "x" * 201])
async def test_invalid_names_are_rejected(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, name: str
) -> None:
    assert (await client.post(REGISTER, json=ask(name=name))).status_code == 422
    assert mailer.sent == []


async def test_an_optional_domain_allowlist_is_enforced(
    client: AsyncClient, enabled: Callable[..., object], mailer: RecordingMailer
) -> None:
    enabled(registration_email_domains="company.example, @Branch.Company.Example")

    other = await client.post(REGISTER, json=ask(email="someone@gmail.com"))
    assert other.status_code == 422
    assert "company.example" in other.json()["detail"]
    assert mailer.sent == []

    for email in ("a@company.example", "b@branch.company.example"):
        assert (await client.post(REGISTER, json=ask(email=email))).status_code == 202
    assert len(mailer.sent) == 2


@pytest.mark.parametrize(
    "extra",
    [
        {"is_active": False},
        {"role": "admin"},
        {"is_admin": True},
        {"password": NEW_PASSWORD},
        {"id": "x"},
    ],
)
async def test_unknown_fields_are_refused_on_request(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, extra: dict[str, object]
) -> None:
    assert (await client.post(REGISTER, json={**ask(), **extra})).status_code == 422
    assert mailer.sent == []


async def test_unknown_fields_are_refused_on_completion(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    await client.post(REGISTER, json=ask())
    token = mailer.link_token()

    for extra in ({"is_active": False}, {"role": "admin"}, {"email": "other@example.com"}):
        body = {"token": token, "password": NEW_PASSWORD, **extra}
        assert (await client.post(COMPLETE, json=body)).status_code == 422
    assert await employee_count(db) == 0
    # The link is still good once asked properly, and makes an ordinary employee.
    assert (
        await client.post(COMPLETE, json={"token": token, "password": NEW_PASSWORD})
    ).status_code == 201


async def test_a_mail_failure_still_gets_the_same_answer_and_logs_no_address(
    client: AsyncClient, enabled: object, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingMailer:
        async def send(self, to: str, subject: str, body: str) -> None:
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

    app.dependency_overrides[get_mailer] = lambda: FailingMailer()
    try:
        with caplog.at_level(logging.WARNING, logger="app.api.registration"):
            response = await client.post(REGISTER, json=ask(email="sara@example.com"))
    finally:
        app.dependency_overrides.pop(get_mailer, None)

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    logged = caplog.text
    assert "SMTPAuthenticationError" in logged
    assert "sara@example.com" not in logged


class RefusingMailer:
    """Raises what smtplib raises; keeps what it was asked to send, to check the log."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.attempts: list[Sent] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.attempts.append(Sent(to, subject, body))
        raise self.error


async def register_with(
    client: AsyncClient, mailer: RefusingMailer, caplog: pytest.LogCaptureFixture
) -> str:
    """Asks for an account with `mailer` in place; returns what was logged."""
    app.dependency_overrides[get_mailer] = lambda: mailer
    try:
        with caplog.at_level(logging.WARNING, logger="app.api.registration"):
            response = await client.post(REGISTER, json=ask(email="sara@example.com"))
    finally:
        app.dependency_overrides.pop(get_mailer, None)
    # The requester never learns anything about the failure.
    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    return caplog.text


async def test_a_refused_message_logs_the_smtp_code_and_a_safe_reason(
    client: AsyncClient, enabled: object, caplog: pytest.LogCaptureFixture
) -> None:
    # A reply that quotes the recipient, a link and a token, as servers sometimes do.
    mailer = RefusingMailer(
        smtplib.SMTPDataError(
            550,
            b"5.7.1 [203.0.113.5] Message to sara@example.com rejected: suspicious link\r\n"
            b"5.7.1 http://localhost:5173/register/complete#eyJlIjoic2FyYUBleGFtcGxlLmNvbSJ9.c2ln\r\n"
            b"5.7.1 https://support.google.com/mail/?p=UnsolicitedMessageError\x00 - gsmtp",
        )
    )

    logged = await register_with(client, mailer, caplog)

    (sent,) = mailer.attempts
    token = LINK.search(sent.body)
    assert token is not None
    assert "SMTPDataError 550" in logged
    assert "suspicious link" in logged and "gsmtp" in logged
    assert "[link support.google.com]" in logged
    for secret in (
        "sara@example.com",
        token.group(1),
        "eyJlIjoic2FyYUBleGFtcGxlLmNvbSJ9",
        "/register/complete",
        sent.subject,
        "Someone asked to create",  # the body
        "\x00",
        "\r",
    ):
        assert secret not in logged, secret


async def test_other_mail_errors_log_only_their_kind(
    client: AsyncClient, enabled: object, caplog: pytest.LogCaptureFixture
) -> None:
    # Its text could contain anything, so none of it is logged.
    mailer = RefusingMailer(OSError("connect to smtp for sara@example.com with secret-value"))

    logged = await register_with(client, mailer, caplog)

    assert "Registration email could not be sent (OSError)" in logged
    assert "sara@example.com" not in logged and "secret-value" not in logged


async def test_a_refused_recipient_logs_no_address(
    client: AsyncClient, enabled: object, caplog: pytest.LogCaptureFixture
) -> None:
    # Not a response exception: its .recipients maps addresses to replies.
    error = smtplib.SMTPRecipientsRefused({"sara@example.com": (550, b"5.1.1 No such user")})

    logged = await register_with(client, RefusingMailer(error), caplog)

    assert "(SMTPRecipientsRefused)" in logged
    assert "sara@example.com" not in logged


def test_smtp_reasons_are_cleaned_and_capped() -> None:
    assert smtp_reason(b"4.7.0 Try\r\n4.7.0 again\tlater") == "4.7.0 Try 4.7.0 again later"
    assert smtp_reason(b"bad \xff byte") == "bad \ufffd byte"
    assert smtp_reason("to <a.b+c@x.example> done") == "to <[address]> done"
    assert smtp_reason("see https://host.example/p?q=1#frag ok") == "see [link host.example] ok"
    assert smtp_reason("id " + "Ab9_-" * 6) == "id [redacted]"
    long = smtp_reason("x " * 1000)
    assert len(long) == SMTP_REASON_MAX_LENGTH and long.endswith("…")


# --- Completing ----------------------------------------------------------------------


async def test_a_password_that_is_too_short_is_rejected_and_nothing_is_created(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    await client.post(REGISTER, json=ask())

    response = await client.post(
        COMPLETE, json={"token": mailer.link_token(), "password": "short-pass"}
    )

    assert response.status_code == 422
    assert await employee_count(db) == 0


async def test_a_link_works_only_once(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    await client.post(REGISTER, json=ask())
    token = mailer.link_token()

    first = await client.post(COMPLETE, json={"token": token, "password": NEW_PASSWORD})
    again = await client.post(COMPLETE, json={"token": token, "password": "another-passphrase"})

    assert first.status_code == 201
    assert (again.status_code, again.json()) == (400, {"detail": LINK_INVALID})
    assert await employee_count(db) == 1
    # The second use changed nothing: the first password still works.
    login = await client.post(LOGIN, json={"email": "sara@example.com", "password": NEW_PASSWORD})
    assert login.status_code == 200


async def test_two_uses_of_a_link_at_once_create_exactly_one_account(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    await client.post(REGISTER, json=ask())
    token = mailer.link_token()

    responses = await asyncio.gather(
        *(client.post(COMPLETE, json={"token": token, "password": NEW_PASSWORD}) for _ in range(2))
    )

    assert sorted(r.status_code for r in responses) == [201, 400]
    assert await employee_count(db) == 1


async def test_tampered_foreign_and_malformed_links_are_rejected(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    await client.post(REGISTER, json=ask())
    token = mailer.link_token()
    payload, signature = token.split(".")
    other_secret = make_settings(**{**REGISTRATION, "registration_token_secret": "x" * 40})
    forged = make_token(
        Registration("sara@example.com", "Sara Supervisor"), other_secret, datetime.now(UTC)
    )

    for bad in (
        f"{payload}x.{signature}",  # payload changed
        f"{payload}.{signature[:-2]}AA",  # signature changed
        forged,  # signed with a different key
        "garbage",
        "a.b.c",
    ):
        response = await client.post(COMPLETE, json={"token": bad, "password": NEW_PASSWORD})
        assert (response.status_code, response.json()) == (400, {"detail": LINK_INVALID}), bad
    assert await employee_count(db) == 0


async def test_an_expired_genuine_link_is_rejected_as_expired(
    client: AsyncClient, enabled: Callable[..., object], db: AsyncSession
) -> None:
    settings = enabled()
    issued = datetime.now(UTC) - timedelta(minutes=30, seconds=1)  # 30-minute links
    token = make_token(Registration("sara@example.com", "Sara Supervisor"), settings, issued)

    response = await client.post(COMPLETE, json={"token": token, "password": NEW_PASSWORD})

    assert (response.status_code, response.json()) == (410, {"detail": LINK_EXPIRED})
    assert await employee_count(db) == 0


async def test_expired_links_that_are_tampered_or_foreign_get_only_the_generic_answer(
    client: AsyncClient, enabled: Callable[..., object], db: AsyncSession
) -> None:
    settings = enabled()
    issued = datetime.now(UTC) - timedelta(hours=1)
    expired = make_token(Registration("sara@example.com", "Sara Supervisor"), settings, issued)
    payload, signature = expired.split(".")
    other_secret = make_settings(**{**REGISTRATION, "registration_token_secret": "x" * 40})
    foreign = make_token(Registration("sara@example.com", "Sara"), other_secret, issued)

    for bad in (f"{payload}x.{signature}", f"{payload}.{signature[:-2]}AA", foreign):
        response = await client.post(COMPLETE, json={"token": bad, "password": NEW_PASSWORD})
        # "Expired" is only ever said after the signature checks out.
        assert (response.status_code, response.json()) == (400, {"detail": LINK_INVALID}), bad
    assert await employee_count(db) == 0


async def test_a_used_link_does_not_say_expired_while_it_is_still_in_time(
    client: AsyncClient, enabled: object, mailer: RecordingMailer
) -> None:
    await client.post(REGISTER, json=ask())
    token = mailer.link_token()
    await client.post(COMPLETE, json={"token": token, "password": NEW_PASSWORD})

    again = await client.post(COMPLETE, json={"token": token, "password": NEW_PASSWORD})

    assert (again.status_code, again.json()) == (400, {"detail": LINK_INVALID})


async def test_asking_again_resends_with_the_same_answer_and_creates_nothing(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession
) -> None:
    first = await client.post(REGISTER, json=ask())
    again = await client.post(REGISTER, json=ask())  # "Resend confirmation email"

    assert (first.status_code, first.json()) == (202, {"detail": REQUESTED})
    assert (again.status_code, again.json()) == (202, {"detail": REQUESTED})
    assert [mail.to for mail in mailer.sent] == ["sara@example.com"] * 2
    assert all("/register/complete#" in mail.body for mail in mailer.sent)
    assert await employee_count(db) == 0  # nothing exists until a link is used


async def test_several_valid_links_for_one_address_create_exactly_one_account(
    client: AsyncClient, enabled: Callable[..., object], mailer: RecordingMailer, db: AsyncSession
) -> None:
    settings = enabled()
    await client.post(REGISTER, json=ask())
    emailed = mailer.link_token()
    # An earlier link, still within its 30 minutes, from a previous request.
    earlier = make_token(
        Registration("sara@example.com", "Sara Supervisor"),
        settings,
        datetime.now(UTC) - timedelta(minutes=10),
    )
    assert earlier != emailed

    first = await client.post(COMPLETE, json={"token": emailed, "password": NEW_PASSWORD})
    second = await client.post(COMPLETE, json={"token": earlier, "password": "other-passphrase"})

    assert first.status_code == 201
    assert (second.status_code, second.json()) == (400, {"detail": LINK_INVALID})
    assert await employee_count(db) == 1
    login = await client.post(LOGIN, json={"email": "sara@example.com", "password": NEW_PASSWORD})
    assert login.status_code == 200  # the second link changed nothing


async def test_a_link_for_an_address_that_got_an_account_meanwhile_is_rejected(
    client: AsyncClient,
    enabled: object,
    mailer: RecordingMailer,
    make_employee: EmployeeFactory,
    db: AsyncSession,
) -> None:
    await client.post(REGISTER, json=ask(email="sara@example.com"))
    await make_employee(email="sara@example.com", full_name="Sara Seeded")

    response = await client.post(
        COMPLETE, json={"token": mailer.link_token(), "password": NEW_PASSWORD}
    )

    assert response.status_code == 400
    employee = await stored(db, "sara@example.com")
    assert employee is not None and employee.full_name == "Sara Seeded"  # untouched


# --- Rate limiting -------------------------------------------------------------------


async def test_requests_per_address_are_limited_the_same_way_for_any_address(
    client_from: ClientFrom,
    enabled: Callable[..., object],
    mailer: RecordingMailer,
    make_employee: EmployeeFactory,
) -> None:
    enabled(registration_max_per_email=2)
    await make_employee(email="layla@example.com")

    for email in ("layla@example.com", "nobody@example.com"):  # one with an account, one without
        statuses = [
            (
                await client_from(f"198.51.100.{n}").post(
                    REGISTER, json=ask(email=f" {email.upper()}")
                )
            ).status_code
            for n in range(3)  # different addresses: the limit follows the email
        ]
        assert statuses == [202, 202, 429]
    assert len(mailer.sent) == 4  # refused requests send nothing


async def test_resending_from_one_browser_stops_at_the_per_address_limit(
    client: AsyncClient, enabled: object, mailer: RecordingMailer
) -> None:
    responses = [await client.post(REGISTER, json=ask()) for _ in range(4)]  # default: 3

    assert [r.status_code for r in responses] == [202, 202, 202, 429]
    assert 1 <= int(responses[-1].headers["Retry-After"]) <= 900  # the 15-minute window
    assert len(mailer.sent) == 3  # the refused request sends nothing


async def test_requests_per_source_address_are_limited(
    client_from: ClientFrom, enabled: Callable[..., object], mailer: RecordingMailer
) -> None:
    enabled(registration_max_per_ip=2)
    sender = client_from("203.0.113.9")

    responses = [
        await sender.post(REGISTER, json=ask(email=f"user{n}@example.com")) for n in range(3)
    ]

    assert [r.status_code for r in responses] == [202, 202, 429]
    assert int(responses[-1].headers["Retry-After"]) >= 1
    assert len(mailer.sent) == 2
    other = await client_from("203.0.113.10").post(REGISTER, json=ask(email="user9@example.com"))
    assert other.status_code == 202


EDGE_PEER = "10.231.0.9"  # stands for the hosting platform's internal proxy


async def test_without_client_ip_header_a_spoofed_edge_header_is_ignored(
    client_from: ClientFrom, enabled: Callable[..., object], mailer: RecordingMailer
) -> None:
    enabled(registration_max_per_ip=2)

    statuses = [
        (
            await client_from(EDGE_PEER, {"CF-Connecting-IP": f"192.0.2.{n}"}).post(
                REGISTER, json=ask(email=f"user{n}@example.com")
            )
        ).status_code
        for n in range(3)
    ]

    assert statuses == [202, 202, 429]  # all counted against the connecting address
    assert len(mailer.sent) == 2


async def test_registration_uses_the_same_client_address_as_sign_in(
    client_from: ClientFrom,
    enabled: Callable[..., object],
    mailer: RecordingMailer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enabled(client_ip_header="cf-connecting-ip", registration_max_per_ip=2)
    resolved: list[str] = []
    real = throttle.resolve_client_ip

    def recording(request: Request, settings: Settings) -> str:
        resolved.append(real(request, settings))
        return resolved[-1]

    monkeypatch.setattr(throttle, "resolve_client_ip", recording)
    first = client_from(
        EDGE_PEER, {"CF-Connecting-IP": "198.51.100.7", "X-Forwarded-For": "1.2.3.4"}
    )
    second = client_from(EDGE_PEER, {"CF-Connecting-IP": "198.51.100.8"})

    statuses = [
        (await first.post(REGISTER, json=ask(email=f"user{n}@example.com"))).status_code
        for n in range(3)
    ]
    assert statuses == [202, 202, 429]  # the first client's own limit
    assert (await second.post(REGISTER, json=ask(email="user9@example.com"))).status_code == 202
    assert (
        await client_from(EDGE_PEER).post(REGISTER, json=ask(email="u@example.com"))
    ).status_code == 202
    assert resolved == ["198.51.100.7"] * 3 + ["198.51.100.8", EDGE_PEER]
    assert len(mailer.sent) == 4


async def test_registration_does_not_touch_login_throttling_or_seeded_logins(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, make_employee: EmployeeFactory
) -> None:
    await make_employee(email="layla@example.com")
    for _ in range(3):
        await client.post(REGISTER, json=ask(email="layla@example.com"))

    login = await client.post(LOGIN, json={"email": "layla@example.com", "password": TEST_PASSWORD})
    assert login.status_code == 200


async def test_a_foreign_origin_cannot_request_registration(
    client: AsyncClient, enabled: object, mailer: RecordingMailer
) -> None:
    response = await client.post(REGISTER, json=ask(), headers={"Origin": "https://evil.example"})

    assert response.status_code == 403
    assert mailer.sent == []


# --- Startup and configuration ---------------------------------------------------------


async def test_the_api_refuses_to_start_with_registration_on_but_mail_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    incomplete = make_settings(registration_enabled=True, app_base_url="http://localhost:5173")
    monkeypatch.setattr(main, "get_settings", lambda: incomplete)
    with pytest.raises(RuntimeError) as error:
        async with main.lifespan(app):
            pass
    message = str(error.value)
    for name in (
        "REGISTRATION_TOKEN_SECRET",
        "SMTP_HOST",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "MAIL_FROM",
    ):
        assert name in message

    monkeypatch.setattr(main, "get_settings", lambda: make_settings(**REGISTRATION))
    async with main.lifespan(app):  # starts once everything is set
        pass


@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"app_base_url": "https://rooms.example.test/path"}, "APP_BASE_URL"),
        ({"app_base_url": "https://elsewhere.example", "cors_origins": [BASE_URL]}, "CORS_ORIGINS"),
        (
            {
                "app_base_url": "http://rooms.example.test",
                "cors_origins": ["http://rooms.example.test"],
            },
            "https",
        ),
        ({"registration_email_domains": "not a domain"}, "REGISTRATION_EMAIL_DOMAINS"),
        ({"registration_link_minutes": 0}, "registration_link_minutes"),
        ({"registration_token_secret": "too-short"}, "registration_token_secret"),
    ],
)
def test_registration_settings_are_validated(overrides: dict[str, object], rule: str) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(**{**REGISTRATION, **overrides})
    assert rule in str(error.value)
    assert "not-a-real-app-password" not in str(error.value)


# --- The SMTP sender (no network) -------------------------------------------------------


async def test_the_smtp_sender_uses_verified_starttls_then_logs_in_and_sends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            calls.append(("connect", (host, port)))

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *exc: object) -> None:
            calls.append(("quit", None))

        def starttls(self, context: ssl.SSLContext) -> None:
            calls.append(("starttls", context))

        def login(self, user: str, password: str) -> None:
            calls.append(("login", (user, password)))

        def send_message(self, message: object) -> None:
            calls.append(("send", message))

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    settings = make_settings(**{**REGISTRATION, "smtp_port": 587})

    await SmtpMailer(settings).send("sara@example.com", "Subject line", "Plain body")

    assert [name for name, _ in calls] == ["connect", "starttls", "login", "send", "quit"]
    assert calls[0][1] == ("smtp.example.test", 587)
    context = calls[1][1]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert calls[2][1] == ("sender@example.test", "not-a-real-app-password")
    message = calls[3][1]
    assert message["To"] == "sara@example.com"
    assert message["From"] == "Meeting Room Booking <sender@example.test>"
    assert message["Subject"] == "Subject line"
    assert message.get_content_type() == "text/plain"


async def test_the_smtp_sender_refuses_to_send_without_configuration() -> None:
    with pytest.raises(RuntimeError):
        await SmtpMailer(make_settings()).send("sara@example.com", "s", "b")


@pytest.mark.parametrize("field", ["role", "is_admin"])
async def test_no_registration_field_can_ask_for_a_role(
    client: AsyncClient, enabled: object, mailer: RecordingMailer, db: AsyncSession, field: str
) -> None:
    asked = await client.post(REGISTER, json={**ask(), field: "admin"})
    assert asked.status_code == 422
    assert mailer.sent == []

    await client.post(REGISTER, json=ask(email="sara@example.com"))
    completed = await client.post(
        COMPLETE, json={"token": mailer.link_token(), "password": NEW_PASSWORD, field: "admin"}
    )
    assert completed.status_code == 422
    assert await employee_count(db) == 0
