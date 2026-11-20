"""The real channels, tested with fake Twilio and SMTP clients. Nothing is ever sent."""

from __future__ import annotations

from typing import ClassVar

import pytest

from notifier.channels import (
    ChannelError,
    ConsoleChannel,
    NotVerified,
    SmtpEmailChannel,
    TwilioSmsChannel,
)


class FakeTwilioClient:
    """Looks like `twilio.rest.Client` for what we use: `.messages.create(...)`."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.created: list[dict] = []
        self.messages = self

    def create(self, **kw):
        if self.error:
            raise self.error
        self.created.append(kw)

        class M:
            sid = "SM123"

        return M()


def twilio_error(code: int, msg: str = "x"):
    from twilio.base.exceptions import TwilioRestException

    return TwilioRestException(400, "/Messages", msg, code)


def test_sms_goes_to_twilio_with_the_from_number() -> None:
    client = FakeTwilioClient()
    ch = TwilioSmsChannel(client, from_number="+12075550000")
    assert ch.send("+12075550101", "hello") == "SM123"
    assert client.created == [
        {"to": "+12075550101", "from_": "+12075550000", "body": "hello"}
    ]


def test_an_unverified_trial_number_is_a_clear_error() -> None:
    ch = TwilioSmsChannel(
        FakeTwilioClient(twilio_error(21608)), from_number="+12075550000"
    )
    with pytest.raises(NotVerified, match="not verified"):
        ch.send("+12075550101", "hello")


def test_other_twilio_errors_become_channel_errors_without_the_phone_number() -> None:
    ch = TwilioSmsChannel(
        FakeTwilioClient(twilio_error(30008, "Unknown error")),
        from_number="+12075550000",
    )
    with pytest.raises(ChannelError) as err:
        ch.send("+12075550101", "hello")
    assert "30008" in str(err.value) and "+12075550101" not in str(err.value)


def test_a_trial_account_that_cannot_send_custom_text_says_so() -> None:
    """Twilio trials only send predefined templates (error 572006); our alerts are custom text."""
    ch = TwilioSmsChannel(
        FakeTwilioClient(twilio_error(572006)), from_number="+12075550000"
    )
    with pytest.raises(ChannelError) as err:
        ch.send("+12075550100", "Campsite open")
    assert "predefined" in str(err.value) and "paid" in str(err.value)
    assert "+12075550100" not in str(err.value)


def test_a_network_error_is_a_channel_error() -> None:
    ch = TwilioSmsChannel(FakeTwilioClient(OSError("down")), from_number="+12075550000")
    with pytest.raises(ChannelError):
        ch.send("+12075550101", "hello")


def test_twilio_from_env_needs_all_three_settings() -> None:
    with pytest.raises(ChannelError, match="TWILIO_AUTH_TOKEN"):
        TwilioSmsChannel.from_env(
            {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_FROM_NUMBER": "+1"}
        )


class FakeSmtp:
    instances: ClassVar[list[FakeSmtp]] = []

    def __init__(self, host, port, timeout=None) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self.log: list = []
        FakeSmtp.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **kw):
        self.log.append("starttls")

    def login(self, user, password):
        self.log.append(("login", user))

    def send_message(self, msg):
        self.log.append(
            ("send", msg["To"], msg["Subject"], msg.get_content().strip(), msg["From"])
        )


def test_email_uses_starttls_login_subject_and_from() -> None:
    FakeSmtp.instances.clear()
    ch = SmtpEmailChannel(
        "smtp.example.com", 587, "u", "p", "alerts@example.com", smtp_class=FakeSmtp
    )
    ch.send("fran@example.com", "body text", subject="Campsite open")
    log = FakeSmtp.instances[0].log
    assert log[0] == "starttls" and log[1] == ("login", "u")
    assert log[2] == (
        "send",
        "fran@example.com",
        "Campsite open",
        "body text",
        "alerts@example.com",
    )
    assert FakeSmtp.instances[0].timeout  # never waits forever


def test_an_email_failure_is_a_channel_error() -> None:
    class Broken(FakeSmtp):
        def send_message(self, msg):
            raise OSError("refused")

    ch = SmtpEmailChannel("h", 587, "u", "p", "a@b.co", smtp_class=Broken)
    with pytest.raises(ChannelError):
        ch.send("x@y.co", "t", subject="s")


def test_a_header_cannot_be_injected_through_the_subject() -> None:
    FakeSmtp.instances.clear()
    ch = SmtpEmailChannel("h", 587, "u", "p", "a@b.co", smtp_class=FakeSmtp)
    ch.send("x@y.co", "t", subject="Hi\r\nBcc: evil@x.co")
    sent = FakeSmtp.instances[0].log[-1]
    assert "\n" not in sent[2] and "\r" not in sent[2]


def test_console_channel_prints_and_records(capsys) -> None:
    ch = ConsoleChannel("sms")
    assert ch.send("+12075550101", "hello").startswith("console")
    assert "hello" in capsys.readouterr().out
    assert ch.sent[0][1] == "hello"
