"""The channels: Twilio SMS, SMTP email and a console one for demos. Each has a fake in the tests.

`send(to, text, subject=None) -> provider id`; raises `ChannelError` on any failure. Errors never
include the phone number or address, so they are safe to log.
"""

from __future__ import annotations

import smtplib
from collections.abc import Mapping
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any, Protocol

from .errors import ChannelError, NotVerified

TWILIO_UNVERIFIED = (
    21608  # "The number is unverified": a trial account texting an unknown number
)
TWILIO_TRIAL_TEMPLATES_ONLY = 572006  # "Invalid template name": a trial account may only send Twilio's own templates


class Channel(Protocol):
    name: str

    def send(self, to: str, text: str, subject: str | None = None) -> str: ...


class TwilioSmsChannel:
    name = "sms"

    def __init__(self, client: Any, from_number: str) -> None:
        self.client = client
        self.from_number = from_number

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> TwilioSmsChannel:
        for var in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"):
            if not env.get(var):
                raise ChannelError(f"{var} is not set (see .env.example)")
        from twilio.rest import (
            Client,
        )  # imported here so tests and the demo need no account

        client = Client(env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"])
        return cls(client, env["TWILIO_FROM_NUMBER"])

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        from twilio.base.exceptions import TwilioRestException

        try:
            message = self.client.messages.create(
                to=to, from_=self.from_number, body=text
            )
        except TwilioRestException as err:
            if err.code == TWILIO_UNVERIFIED:
                raise NotVerified(
                    "this number is not verified in the Twilio trial account"
                ) from None
            if err.code == TWILIO_TRIAL_TEMPLATES_ONLY:
                raise ChannelError(
                    "Twilio trial accounts can only send predefined templates (error 572006); "
                    "our alerts are custom text, so SMS needs a paid account"
                ) from None
            raise ChannelError(f"Twilio error {err.code} (HTTP {err.status})") from None
        except Exception as err:  # noqa: BLE001 - network, timeouts, bad credentials...
            raise ChannelError(f"SMS failed: {type(err).__name__}") from None
        return str(message.sid)


class SmtpEmailChannel:
    name = "email"

    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        password: str,
        from_addr: str,
        smtp_class: Any = smtplib.SMTP,
        timeout: float = 15.0,
    ) -> None:
        self.host, self.port = host, port
        self.user, self.password, self.from_addr = user, password, from_addr
        self.smtp_class, self.timeout = smtp_class, timeout

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SmtpEmailChannel:
        for var in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"):
            if not env.get(var):
                raise ChannelError(f"{var} is not set (see .env.example)")
        return cls(
            env["SMTP_HOST"],
            int(env.get("SMTP_PORT") or 587),
            env["SMTP_USER"],
            env["SMTP_PASSWORD"],
            env["SMTP_FROM"],
        )

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        msg = EmailMessage()
        msg["From"], msg["To"] = self.from_addr, to
        # One line only: a newline in a header would let text add headers of its own.
        msg["Subject"] = " ".join((subject or "TrailMate").split())
        msg["Message-ID"] = make_msgid(domain="trailmate.invalid")
        msg.set_content(text)
        try:
            with self.smtp_class(self.host, self.port, timeout=self.timeout) as smtp:
                smtp.starttls()
                smtp.login(self.user, self.password)
                smtp.send_message(msg)
        except Exception as err:  # noqa: BLE001
            raise ChannelError(f"email failed: {type(err).__name__}") from None
        return str(msg["Message-ID"])


class ConsoleChannel:
    """Prints instead of sending. For the demo and for running without any account."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.sent: list[tuple[str, str, str | None]] = []

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        self.sent.append((to, text, subject))
        head = f"[console {self.name}]" + (f" subject: {subject}" if subject else "")
        print(f"{head}\n{text}\n")
        return f"console-{len(self.sent)}"
