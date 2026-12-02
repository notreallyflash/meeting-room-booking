"""Mail provider selection and the Brevo HTTPS provider.

No real email is sent and no network is used: http.client.HTTPSConnection is
replaced by a recording fake.
"""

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
from app.mail import BrevoMailer, MailApiError, SmtpMailer, get_mailer, text_to_html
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

    def __init__(self, host: str, timeout: float, context: ssl.SSLContext) -> None:
        self.host, self.timeout, self.context = host, timeout, context
        self.requests: list[dict[str, Any]] = []
        self.closed = False
        FakeConnection.instances.append(self)

    def request(self, method: str, path: str, body: bytes, headers: dict[str, str]) -> None:
        self.requests.append({"method": method, "path": path, "body": body, "headers": headers})

    def getresponse(self) -> FakeResponse:
        return FakeConnection.reply

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def brevo_http(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[FakeConnection]]:
    FakeConnection.instances = []
    FakeConnection.reply = FakeResponse(201, b'{"messageId":"<1@smtp-relay.mailin.fr>"}')
    monkeypatch.setattr(mail.http.client, "HTTPSConnection", FakeConnection)

    def no_smtp(*_args: object, **_kwargs: object) -> None:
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
