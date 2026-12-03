"""Mail provider selection and the Brevo HTTPS provider.

No real email is sent and no network is used: http.client.HTTPSConnection is
replaced by a recording fake.
"""

import http.client
import json
import logging
import re
import smtplib
import ssl
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app import mail, main
from app.api.registration import REQUESTED
from app.config import BREVO_SENDER_NAME_MAX_LENGTH
from app.mail import (
    BrevoMailer,
    MailApiError,
    SmtpMailer,
    brevo_message_id,
    brevo_refusal,
    get_mailer,
    text_to_html,
)
from app.main import app
from tests.conftest import EmployeeFactory, SettingsSetter, make_settings
from tests.test_registration import BASE_URL, COMPLETE, REGISTER, REGISTRATION

API_KEY = "xkeysib-not-a-real-key-0123456789"
BREVO = {
    **{k: v for k, v in REGISTRATION.items() if not k.startswith("smtp_")},
    "mail_provider": "brevo",
    "brevo_api_key": API_KEY,
}


class FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self, amount: int | None = None) -> bytes:
        return self._body if amount is None else self._body[:amount]


class FakeConnection:
    """Stands in for http.client.HTTPSConnection; records every call."""

    instances: list["FakeConnection"] = []
    reply = FakeResponse(201, b'{"messageId":"<1@smtp-relay.mailin.fr>"}')
    # Raised by request() or getresponse() to stand for a network failure or timeout.
    failure: BaseException | None = None
    fail_at = "request"
    # Every attempt to use SMTP. It must stay empty with MAIL_PROVIDER=brevo; the
    # AssertionError alone would be swallowed by the background task's error handling.
    smtp_calls: list[object] = []

    def __init__(self, host: str, timeout: float, context: ssl.SSLContext) -> None:
        self.host, self.timeout, self.context = host, timeout, context
        self.requests: list[dict[str, Any]] = []
        self.closed = False
        FakeConnection.instances.append(self)

    def request(self, method: str, path: str, body: bytes, headers: dict[str, str]) -> None:
        self.requests.append({"method": method, "path": path, "body": body, "headers": headers})
        if FakeConnection.failure is not None and FakeConnection.fail_at == "request":
            raise FakeConnection.failure

    def getresponse(self) -> FakeResponse:
        if FakeConnection.failure is not None and FakeConnection.fail_at == "getresponse":
            raise FakeConnection.failure
        return FakeConnection.reply

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def brevo_http(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[FakeConnection]]:
    FakeConnection.instances = []
    FakeConnection.reply = FakeResponse(201, b'{"messageId":"<1@smtp-relay.mailin.fr>"}')
    FakeConnection.failure = None
    FakeConnection.fail_at = "request"
    FakeConnection.smtp_calls = []
    monkeypatch.setattr(mail.http.client, "HTTPSConnection", FakeConnection)

    def no_smtp(*args: object, **_kwargs: object) -> None:
        FakeConnection.smtp_calls.append(args)
        raise AssertionError("SMTP must never be used when MAIL_PROVIDER=brevo")

    monkeypatch.setattr(smtplib, "SMTP", no_smtp)
    yield FakeConnection


# --- Provider selection ----------------------------------------------------------------


def test_smtp_stays_the_default_provider() -> None:
    assert make_settings().mail_provider == "smtp"
    assert isinstance(get_mailer(make_settings(**REGISTRATION)), SmtpMailer)


def test_brevo_is_chosen_only_when_configured() -> None:
    assert isinstance(get_mailer(make_settings(**BREVO)), BrevoMailer)


def test_an_unknown_provider_is_refused() -> None:
    with pytest.raises(ValidationError):
        make_settings(mail_provider="sendgrid")


def test_the_api_key_never_appears_in_settings_output() -> None:
    settings = make_settings(**BREVO)
    assert API_KEY not in repr(settings) and API_KEY not in str(settings.model_dump())


def test_brevo_needs_its_own_settings_and_not_the_smtp_ones() -> None:
    assert make_settings(**BREVO).missing_registration_settings() == []
    missing = make_settings(
        **{**BREVO, "brevo_api_key": None, "mail_from": None}
    ).missing_registration_settings()
    assert missing == ["BREVO_API_KEY", "MAIL_FROM"]


async def test_the_api_refuses_to_start_with_brevo_but_no_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    incomplete = make_settings(**{**BREVO, "brevo_api_key": None})
    monkeypatch.setattr(main, "get_settings", lambda: incomplete)
    with pytest.raises(RuntimeError, match="BREVO_API_KEY"):
        async with main.lifespan(app):
            pass


@pytest.mark.parametrize("value", ["not an address", "Name <>", "@example.com", "a@"])
def test_mail_from_must_hold_an_address(value: str) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(mail_from=value)
    assert value not in str(error.value)  # the value itself is never echoed


# --- The Brevo request ----------------------------------------------------------------------


async def test_brevo_sends_one_verified_https_request(brevo_http: type[FakeConnection]) -> None:
    await BrevoMailer(make_settings(**BREVO)).send("sara@example.com", "Subject line", "Body\n")

    (connection,) = brevo_http.instances
    assert connection.host == "api.brevo.com"
    assert connection.timeout == mail.HTTP_TIMEOUT_SECONDS
    assert connection.context.verify_mode == ssl.CERT_REQUIRED
    assert connection.context.check_hostname
    assert connection.closed
    (request,) = connection.requests
    assert (request["method"], request["path"]) == ("POST", "/v3/smtp/email")
    assert request["headers"]["api-key"] == API_KEY
    assert request["headers"]["Content-Type"] == "application/json"
    assert json.loads(request["body"]) == {
        "sender": {"name": "Meeting Room Booking", "email": "sender@example.test"},
        "to": [{"email": "sara@example.com"}],
        "subject": "Subject line",
        # Brevo requires htmlContent without a template; both parts are always sent.
        "htmlContent": text_to_html("Body\n"),
        "textContent": "Body\n",
    }
    assert "replyTo" not in json.loads(request["body"])  # omitted when not configured


async def test_a_bare_sender_address_is_sent_without_a_name(
    brevo_http: type[FakeConnection],
) -> None:
    settings = make_settings(**{**BREVO, "mail_from": "sender@example.test"})
    await BrevoMailer(settings).send("sara@example.com", "s", "b")
    body = json.loads(brevo_http.instances[0].requests[0]["body"])
    assert body["sender"] == {"email": "sender@example.test"}


@pytest.mark.parametrize("status", [400, 401, 402, 403, 429, 500, 503])
async def test_a_refusal_raises_with_the_status(
    brevo_http: type[FakeConnection], status: int
) -> None:
    brevo_http.reply = FakeResponse(status, b'{"code":"unauthorized","message":"Key not found"}')
    with pytest.raises(MailApiError) as error:
        await BrevoMailer(make_settings(**BREVO)).send("sara@example.com", "s", "b")
    assert error.value.status == status
    assert API_KEY not in str(error.value)
    assert brevo_http.instances[0].closed


async def test_the_brevo_sender_refuses_to_send_without_configuration(
    brevo_http: type[FakeConnection],
) -> None:
    with pytest.raises(RuntimeError):
        await BrevoMailer(make_settings(mail_provider="brevo")).send("a@example.com", "s", "b")
    assert brevo_http.instances == []


# --- Through the registration endpoint (database needed) ---------------------------------


async def test_registration_sends_the_same_email_through_brevo(
    client: AsyncClient, use_settings: SettingsSetter, brevo_http: type[FakeConnection]
) -> None:
    use_settings(**BREVO)

    response = await client.post(
        REGISTER, json={"full_name": "Sara Test", "email": "  Sara@Example.com "}
    )

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    (connection,) = brevo_http.instances
    sent = json.loads(connection.requests[0]["body"])
    assert sent["to"] == [{"email": "sara@example.com"}]  # normalised, as for SMTP
    assert sent["subject"] == "Finish creating your Meeting Room Booking account"
    text = sent["textContent"]
    # The confirmation link keeps its format: the token only in the #fragment.
    link = re.search(re.escape(f"{BASE_URL}/register/complete#") + r"[A-Za-z0-9_\-.]+", text)
    assert link is not None
    assert "within 30 minutes" in text
    assert "Sara Test" not in text  # the typed name is never put in the email
    # The HTML part: the same words, and the very same full link, clickable and visible.
    page = sent["htmlContent"]
    assert page == text_to_html(text)
    url = link.group(0)
    assert f'<a href="{url}">{url}</a>' in page
    assert "within 30 minutes" in page and "Sara Test" not in page
    # The token is still valid: completing registration with it works.
    token = url.split("#", 1)[1]
    done = await client.post(COMPLETE, json={"token": token, "password": "a-brand-new-passphrase"})
    assert done.status_code == 201


async def test_the_plain_and_html_parts_say_the_same_for_the_existing_account_email(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    make_employee: EmployeeFactory,
) -> None:
    use_settings(**BREVO)
    await make_employee(email="layla@example.com")

    await client.post(REGISTER, json={"full_name": "Layla", "email": "layla@example.com"})

    sent = json.loads(brevo_http.instances[0].requests[0]["body"])
    assert "already exists" in sent["textContent"]
    assert sent["htmlContent"] == text_to_html(sent["textContent"])
    # The sentence's full stop is not swallowed into the link.
    assert f'<a href="{BASE_URL}/login">{BASE_URL}/login</a>.' in sent["htmlContent"]


# --- The HTML part -----------------------------------------------------------------------------


def test_html_escapes_every_character_that_could_become_markup() -> None:
    hostile = (
        "Hello <script>alert(1)</script> & \"quotes\" 'single'\n"
        "<img src=x onerror=alert(2)> javascript:alert(3)"
    )
    page = text_to_html(hostile)
    assert "<script>" not in page and "<img" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "&amp;" in page and "&quot;quotes&quot;" in page and "&#x27;single&#x27;" in page
    assert "<a " not in page  # javascript: is never made into a link


def test_only_http_links_are_made_clickable_and_attributes_cannot_be_broken() -> None:
    page = text_to_html(
        'See https://ok.example/a?b=1&c=2#frag and http://plain.example/x "then"\n'
        'https://evil.example/"onmouseover=alert(1) ftp://no.example data:text/html,x'
    )
    assert '<a href="https://ok.example/a?b=1&amp;c=2#frag">' in page
    assert '<a href="http://plain.example/x">' in page
    # A quote ends the link, so it can never close the href attribute.
    assert '<a href="https://evil.example/">' in page
    assert "onmouseover=alert(1)" in page and ' onmouseover="' not in page
    assert "ftp://" in page and 'href="ftp' not in page and 'href="data' not in page


def test_paragraphs_and_line_breaks_are_kept() -> None:
    page = text_to_html("First line\nsecond line\n\nNext paragraph\n")
    assert "<p>First line<br>\nsecond line</p>\n<p>Next paragraph</p>" in page
    assert page.startswith('<!DOCTYPE html>\n<html lang="en">')


# --- Reply-To ------------------------------------------------------------------------------------


async def test_a_configured_reply_to_is_sent_by_brevo(brevo_http: type[FakeConnection]) -> None:
    settings = make_settings(**{**BREVO, "mail_reply_to": "replies@example.test"})
    await BrevoMailer(settings).send("sara@example.com", "s", "b")
    body = json.loads(brevo_http.instances[0].requests[0]["body"])
    assert body["replyTo"] == {"email": "replies@example.test"}


async def test_a_configured_reply_to_is_sent_by_smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[object] = []

    class FakeSMTP:
        def __init__(self, *_args: object, **_kwargs: object) -> None: ...
        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *_exc: object) -> None: ...
        def starttls(self, context: ssl.SSLContext) -> None: ...
        def login(self, *_args: object) -> None: ...
        def send_message(self, message: object) -> None:
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    with_reply = make_settings(**{**REGISTRATION, "mail_reply_to": "replies@example.test"})
    await SmtpMailer(with_reply).send("sara@example.com", "s", "b")
    await SmtpMailer(make_settings(**REGISTRATION)).send("sara@example.com", "s", "b")

    assert sent[0]["Reply-To"] == "replies@example.test"
    assert sent[1]["Reply-To"] is None  # omitted when not configured


def test_reply_to_defaults_to_unset() -> None:
    assert make_settings().mail_reply_to is None


@pytest.mark.parametrize(
    "value",
    [
        "not an address",
        "Name <replies@example.test>",
        "a@example.test, b@example.test",
        "a@b@example.test",
        "@example.test",
        "replies@localhost",
        "replies@exa mple.test",
        "réponse@example.test",
        "replies@example.test\r\nBcc: x@example.test",
    ],
)
def test_an_invalid_reply_to_is_refused_without_echoing_it(value: str) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(mail_reply_to=value)
    assert "MAIL_REPLY_TO" in str(error.value)
    assert value not in str(error.value)


async def test_reply_to_is_never_logged(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_settings(**{**BREVO, "mail_reply_to": "replies@example.test"})
    brevo_http.reply = FakeResponse(400, b'{"code":"invalid_parameter","message":"bad"}')
    with caplog.at_level(logging.DEBUG):
        await client.post(REGISTER, json={"full_name": "Sara", "email": "sara@example.com"})
    assert "MailApiError 400" in caplog.text
    assert "replies@example.test" not in caplog.text


async def test_a_brevo_refusal_is_logged_without_secrets_and_not_retried_by_smtp(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_settings(**BREVO)
    brevo_http.reply = FakeResponse(
        401,
        b'{"code":"unauthorized","message":"Key not found for sara@example.com '
        b'xkeysib-not-a-real-key-0123456789 https://app.brevo.com/settings/keys/api"}',
    )

    with caplog.at_level(logging.WARNING, logger="app.api.registration"):
        response = await client.post(
            REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"}
        )

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    assert len(brevo_http.instances) == 1  # one attempt, no fallback (SMTP would raise)
    logged = caplog.text
    assert "MailApiError 401" in logged and "Key not found" in logged
    for secret in (API_KEY, "sara@example.com", "/register/complete", "settings/keys"):
        assert secret not in logged, secret


# --- Sender name length (Brevo: sender.name at most 70 characters) ----------------------


def test_a_sender_name_longer_than_brevo_allows_is_refused_without_echoing_it() -> None:
    name = "N" * (BREVO_SENDER_NAME_MAX_LENGTH + 1)
    sender = f"{name} <sender@example.test>"
    with pytest.raises(ValidationError) as error:
        make_settings(**{**BREVO, "mail_from": sender})
    message = str(error.value)
    assert "MAIL_FROM" in message and "70" in message
    assert name not in message and "sender@example.test" not in message


async def test_a_sender_name_of_exactly_70_characters_is_accepted_and_sent_whole(
    brevo_http: type[FakeConnection],
) -> None:
    name = "Meeting Room Booking " + "x" * (BREVO_SENDER_NAME_MAX_LENGTH - 21)
    assert len(name) == BREVO_SENDER_NAME_MAX_LENGTH
    settings = make_settings(**{**BREVO, "mail_from": f"{name} <sender@example.test>"})
    await BrevoMailer(settings).send("sara@example.com", "s", "b")
    sent = json.loads(brevo_http.instances[0].requests[0]["body"])
    assert sent["sender"] == {"name": name, "email": "sender@example.test"}


def test_the_sender_name_limit_applies_only_to_brevo() -> None:
    long_name = "N" * (BREVO_SENDER_NAME_MAX_LENGTH + 1)
    settings = make_settings(**{**REGISTRATION, "mail_from": f"{long_name} <s@example.test>"})
    assert settings.mail_provider == "smtp"


# --- Acceptance is logged: status and messageId only --------------------------------------


async def test_an_accepted_message_is_logged_with_status_and_message_id_only(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_settings(**BREVO)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = await client.post(
            REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"}
        )

    assert response.status_code == 202
    accepted = [r.getMessage() for r in caplog.records if "Brevo accepted" in r.getMessage()]
    assert accepted == ["Brevo accepted an email (status=201 messageId=<1@smtp-relay.mailin.fr>)"]
    text = json.loads(brevo_http.instances[0].requests[0]["body"])["textContent"]
    token = re.search(r"#(\S+)", text)
    assert token is not None
    for secret in (API_KEY, "sara@example.com", "Sara Test", "/register/complete", token[1]):
        assert secret not in caplog.text, secret
    assert "could not be sent" not in caplog.text


@pytest.mark.parametrize(
    ("status", "reply"),
    [
        (202, b""),  # scheduled: no body promised
        (201, b"not json"),
        (201, b'{"messageId": 7}'),
        (201, b'{"messageId": "sara@example.com"}'),  # not in <...> form
        (201, b'{"messageId": "<a b@c>"}'),  # a space
        (201, b'{"messageId": "<a@b>\\n<injected@line>"}'),  # a line break
    ],
)
async def test_an_acceptance_without_a_usable_message_id_logs_unavailable(
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
    status: int,
    reply: bytes,
) -> None:
    brevo_http.reply = FakeResponse(status, reply)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        await BrevoMailer(make_settings(**BREVO)).send("sara@example.com", "s", "b")
    assert f"Brevo accepted an email (status={status} messageId=unavailable)" in caplog.text
    assert "sara@example.com" not in caplog.text and "injected" not in caplog.text


def test_message_ids_are_kept_only_in_their_expected_form() -> None:
    assert brevo_message_id(b'{"messageId":"<2026.1@smtp-relay.mailin.fr>"}') == (
        "<2026.1@smtp-relay.mailin.fr>"
    )
    assert brevo_message_id(b'{"messageId":"<' + b"a" * 251 + b'>"}') is None
    assert brevo_message_id(b'["<1@x>"]') is None
    assert brevo_message_id(b"\xff") is None


# --- Refusals: Brevo's code logged on its own, nothing secret, no retry ---------------------


async def test_a_realistic_invalid_parameter_reply_logs_its_code_and_message(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_settings(**BREVO)
    brevo_http.reply = FakeResponse(
        400, b'{"code":"invalid_parameter","message":"Invalid sender email"}'
    )
    with caplog.at_level(logging.INFO):
        response = await client.post(
            REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"}
        )

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    assert (
        "Registration email could not be sent "
        "(MailApiError 400 code=invalid_parameter: Invalid sender email)"
    ) in caplog.text
    assert "Brevo accepted" not in caplog.text
    assert len(brevo_http.instances) == 1 and len(brevo_http.instances[0].requests) == 1
    assert brevo_http.smtp_calls == []


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 503])
async def test_a_refusal_leaks_nothing_and_is_neither_retried_nor_sent_by_smtp(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    use_settings(**{**BREVO, "mail_reply_to": "replies@example.test"})
    brevo_http.reply = FakeResponse(
        status,
        json.dumps(
            {
                "code": "unauthorized",
                "message": f"Key {API_KEY} refused for sara@example.com from 203.0.113.9, "
                "see https://app.brevo.com/security/authorised_ips?key=abc",
            }
        ).encode(),
    )
    with caplog.at_level(logging.DEBUG):
        response = await client.post(
            REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"}
        )

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    assert f"MailApiError {status} code=unauthorized:" in caplog.text
    for secret in (API_KEY, "sara@example.com", "replies@example.test", "authorised_ips"):
        assert secret not in caplog.text, secret
    assert len(brevo_http.instances) == 1 and len(brevo_http.instances[0].requests) == 1
    assert brevo_http.instances[0].closed
    assert brevo_http.smtp_calls == []


@pytest.mark.parametrize(
    ("reply", "code", "reason"),
    [
        (
            b'{"code":"missing_parameter","message":"to is missing"}',
            "missing_parameter",
            "to is missing",
        ),
        (b'{"code":"api-key not found","message":"m"}', "api-key not found", "m"),
        (b'{"code":"<b>x</b>","message":"m"}', None, "m"),  # not code-shaped
        (b'{"code":7,"message":"m"}', None, "m"),
        (b'{"code":"","message":"m"}', None, "m"),
        (b"<html>Bad gateway</html>", None, "<html>Bad gateway</html>"),  # not JSON
        (b'{"message":["not","text"]}', None, '{"message":["not","text"]}'),
    ],
)
def test_brevo_refusals_are_split_into_code_and_reason(
    reply: bytes, code: str | None, reason: str
) -> None:
    error = brevo_refusal(400, reply)
    assert (error.status, error.code, error.reason) == (400, code, reason)


async def test_a_code_shaped_like_a_secret_is_redacted_in_the_log(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_settings(**BREVO)
    brevo_http.reply = FakeResponse(401, json.dumps({"code": API_KEY, "message": "m"}).encode())
    with caplog.at_level(logging.WARNING, logger="app.api.registration"):
        await client.post(REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"})
    assert "MailApiError 401 code=[redacted]: m" in caplog.text
    assert API_KEY not in caplog.text


# --- Network failures and timeouts: kind of error only, one attempt, no fallback ----------


@pytest.mark.parametrize("fail_at", ["request", "getresponse"])
@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("timed out talking to api.brevo.com for sara@example.com"),
        ConnectionRefusedError("refused: xkeysib-not-a-real-key-0123456789"),
        ssl.SSLCertVerificationError("certificate verify failed for sara@example.com"),
        http.client.RemoteDisconnected("closed while sending to sara@example.com"),
        OSError("network unreachable for sara@example.com"),
    ],
    ids=lambda failure: type(failure).__name__,
)
async def test_a_network_failure_or_timeout_logs_only_its_kind_and_is_not_retried(
    client: AsyncClient,
    use_settings: SettingsSetter,
    brevo_http: type[FakeConnection],
    caplog: pytest.LogCaptureFixture,
    failure: BaseException,
    fail_at: str,
) -> None:
    use_settings(**BREVO)
    brevo_http.failure, brevo_http.fail_at = failure, fail_at
    with caplog.at_level(logging.INFO):
        response = await client.post(
            REGISTER, json={"full_name": "Sara Test", "email": "sara@example.com"}
        )

    assert (response.status_code, response.json()) == (202, {"detail": REQUESTED})
    assert f"Registration email could not be sent ({type(failure).__name__})" in caplog.text
    for secret in (API_KEY, "sara@example.com", "api.brevo.com", "/register/complete"):
        assert secret not in caplog.text, secret
    assert "Brevo accepted" not in caplog.text
    (connection,) = brevo_http.instances  # one connection, one request: no retry
    assert len(connection.requests) == 1 and connection.closed
    assert brevo_http.smtp_calls == []  # no fallback to SMTP
