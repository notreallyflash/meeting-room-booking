"""Outgoing email over SMTP with STARTTLS, using only the standard library.

Works with any SMTP provider (for the demo, Gmail with an app password on
smtp.gmail.com:587). Sending blocks, so it runs on a worker thread.

Route handlers depend on `get_mailer`, never on SmtpMailer directly, so the
tests can put a recording fake in its place. There is no "print instead of
send" mode: if mail is not configured, registration is off or the API refuses
to start (see main.lifespan).
"""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from typing import Annotated, Protocol

from fastapi import Depends

from app.config import AppSettings, Settings

SMTP_TIMEOUT_SECONDS = 20


class Mailer(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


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

    async def send(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = to
        message["Subject"] = subject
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


def get_mailer(settings: AppSettings) -> Mailer:
    return SmtpMailer(settings)


AppMailer = Annotated[Mailer, Depends(get_mailer)]
