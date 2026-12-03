"""Outgoing email, using only the standard library.

Two providers, chosen with MAIL_PROVIDER. There is no fallback between them: a
failure with the configured provider is logged, never retried through the other.

- smtp (default): SMTP with STARTTLS. Works with any SMTP provider (for local
  development, Gmail with an app password on smtp.gmail.com:587).
- brevo: Brevo's HTTPS transactional email API, for hosts that block outgoing
  SMTP ports (Render's free web services do).

Sending blocks, so it runs on a worker thread.

Route handlers depend on `get_mailer`, never on a provider class directly, so
the tests can put a recording fake in its place. There is no "print instead of
send" mode: if mail is not configured, registration is off or the API refuses
to start (see main.lifespan).
"""

import asyncio
import html
import http.client
import json
import logging
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Annotated, Protocol

from fastapi import Depends

from app.config import AppSettings, Settings

SMTP_TIMEOUT_SECONDS = 20
HTTP_TIMEOUT_SECONDS = 20

BREVO_HOST = "api.brevo.com"
BREVO_SEND_PATH = "/v3/smtp/email"
# Longest part of an error reply kept for the log (it is sanitised again before logging).
BREVO_REPLY_MAX_BYTES = 4096

# Through uvicorn's logger, like the start-up summary in main.py: under uvicorn only
# its loggers have a handler, so an INFO line on any other logger would never appear.
logger = logging.getLogger("uvicorn.error")

# Brevo's messageId is "<...@smtp-relay.mailin.fr>": printable ASCII without spaces or
# angle brackets inside (the class is ! to ; then = then ? to ~). Anything else is not
# logged. It names the message, never the recipient.
_MESSAGE_ID = re.compile(r"<[!-;=?-~]{1,250}>")
# Brevo's error codes ("invalid_parameter", "unauthorized", "api-key not found" ...).
# Anything else is not kept as a code; it stays only in the (sanitised) reason.
_ERROR_CODE = re.compile(r"[A-Za-z][A-Za-z0-9 _-]{0,63}")


# http(s) links in a plain-text body. Whitespace, quotes and angle brackets end a link.
_LINK = re.compile(r"""https?://[^\s<>"']+""")
# Punctuation that ends a sentence after a link ("sign in at https://.../login.") is
# not part of the link. A registration token never ends with one of these: it ends
# with base64url characters.
_TRAILING_PUNCTUATION = ".,;:!?)"


def _paragraph_html(text: str) -> str:
    """One paragraph: every character escaped; http(s) URLs become links showing the URL."""
    parts: list[str] = []
    position = 0
    for match in _LINK.finditer(text):
        url = match.group(0).rstrip(_TRAILING_PUNCTUATION)
        parts.append(html.escape(text[position : match.start()]))
        # The visible text is the full URL, so the reader sees exactly where it goes.
        escaped = html.escape(url, quote=True)
        parts.append(f'<a href="{escaped}">{escaped}</a>')
        position = match.start() + len(url)
    parts.append(html.escape(text[position:]))
    return "<br>\n".join("".join(parts).split("\n"))


def text_to_html(body: str) -> str:
    """The HTML equivalent of a plain-text email: the same words and the same links.

    Everything is HTML-escaped, so no text can become markup. Blank lines separate
    paragraphs; other line breaks are kept as <br>. Only http and https URLs become
    links (never javascript: or any other scheme), and each link shows its full URL.
    """
    paragraphs = [part.strip("\n") for part in body.split("\n\n")]
    inner = "\n".join(f"<p>{_paragraph_html(part)}</p>" for part in paragraphs if part.strip())
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="utf-8"></head>\n'
        f"<body>\n{inner}\n</body>\n</html>\n"
    )


class Mailer(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class MailApiError(Exception):
    """The email API refused the message.

    `reason` is its message (or the raw reply): sanitise before logging. `code` is its
    error code, only if it looks like one (letters, digits, spaces, _ and -), else None.
    """

    def __init__(self, status: int, reason: str, code: str | None = None) -> None:
        super().__init__(f"Email API answered {status}")
        self.status = status
        self.reason = reason
        self.code = code


def _json_object(reply: bytes) -> dict[str, object]:
    """The reply as a JSON object, or {} if it is not one."""
    try:
        body = json.loads(reply.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def brevo_refusal(status: int, reply: bytes) -> MailApiError:
    """Brevo's error reply {"code": ..., "message": ...} as a MailApiError.

    A reply that is not in that shape is kept whole as the reason (still unlogged here).
    """
    body = _json_object(reply)
    code, message = body.get("code"), body.get("message")
    reason = message if isinstance(message, str) else reply.decode("utf-8", errors="replace")
    if not (isinstance(code, str) and _ERROR_CODE.fullmatch(code)):
        code = None
    return MailApiError(status, reason, code)


def brevo_message_id(reply: bytes) -> str | None:
    """Brevo's messageId from an acceptance reply, only if it has the expected form."""
    message_id = _json_object(reply).get("messageId")
    if isinstance(message_id, str) and _MESSAGE_ID.fullmatch(message_id):
        return message_id
    return None


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        # Configuration is checked when sending, not here: this is built for every
        # registration request, including ones refused because registration is off.
        # main.lifespan refuses to start with registration on and mail unconfigured.
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._username = settings.smtp_username
        self._password = settings.smtp_password
        self._sender = settings.mail_from
        self._reply_to = settings.mail_reply_to

    async def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = to
        message["Subject"] = subject
        if self._reply_to:
            message["Reply-To"] = self._reply_to
        message.set_content(body)  # plain text only: nothing in it is ever rendered as HTML
        await asyncio.to_thread(self._send, message)

    def _send(self, message: EmailMessage) -> None:
        if not (self._host and self._username and self._password and self._sender):
            raise RuntimeError("Outgoing mail is not configured")
        # The certificate and host name are verified: the app password crosses this link.
        context = ssl.create_default_context()
        with smtplib.SMTP(self._host, self._port, timeout=SMTP_TIMEOUT_SECONDS) as smtp:
            smtp.starttls(context=context)
            smtp.login(self._username, self._password.get_secret_value())
            smtp.send_message(message)


class BrevoMailer:
    """Brevo's transactional email API: POST https://api.brevo.com/v3/smtp/email.

    Sent with http.client rather than urllib on purpose: http.client never follows
    redirects, so the api-key header can only ever go to api.brevo.com. The TLS
    certificate and host name are verified with the system's trusted CAs.
    """

    def __init__(self, settings: Settings) -> None:
        self._api_key = settings.brevo_api_key
        self._sender = settings.mail_from
        self._reply_to = settings.mail_reply_to

    async def send(self, to: str, subject: str, body: str) -> None:
        await asyncio.to_thread(self._send, to, subject, body)

    def _payload(self, to: str, subject: str, body: str) -> bytes:
        name, address = parseaddr(self._sender or "")
        sender: dict[str, str] = {"email": address}
        if name:
            sender["name"] = name
        message: dict[str, object] = {
            "sender": sender,
            "to": [{"email": to}],
            "subject": subject,
            # Brevo requires htmlContent when no template is used. It carries the same
            # words and links as the plain-text part, fully escaped (text_to_html).
            # Brevo Free rewrites links for click tracking and this cannot be switched
            # off there, so the delivered verification link, including its #fragment
            # token, must be checked by hand before registration is enabled
            # (DEPLOYMENT.md, section 7).
            "htmlContent": text_to_html(body),
            "textContent": body,
        }
        if self._reply_to:
            message["replyTo"] = {"email": self._reply_to}
        return json.dumps(message).encode("utf-8")

    def _send(self, to: str, subject: str, body: str) -> None:
        if not (self._api_key and self._sender):
            raise RuntimeError("Outgoing mail is not configured")
        payload = self._payload(to, subject, body)
        connection = http.client.HTTPSConnection(
            BREVO_HOST, timeout=HTTP_TIMEOUT_SECONDS, context=ssl.create_default_context()
        )
        try:
            connection.request(
                "POST",
                BREVO_SEND_PATH,
                body=payload,
                headers={
                    "api-key": self._api_key.get_secret_value(),
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            response = connection.getresponse()
            reply = response.read(BREVO_REPLY_MAX_BYTES)
        finally:
            connection.close()
        if not 200 <= response.status < 300:
            raise brevo_refusal(response.status, reply)
        # One line per accepted message, to match against Brevo's own logs. Only the
        # status and Brevo's messageId: never the recipient, the content or the key.
        logger.info(
            "Brevo accepted an email (status=%s messageId=%s)",
            response.status,
            brevo_message_id(reply) or "unavailable",
        )


def get_mailer(settings: AppSettings) -> Mailer:
    if settings.mail_provider == "brevo":
        return BrevoMailer(settings)
    return SmtpMailer(settings)


AppMailer = Annotated[Mailer, Depends(get_mailer)]
