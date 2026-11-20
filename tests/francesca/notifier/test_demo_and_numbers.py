"""The demo command and the Twilio verified-number check."""

from __future__ import annotations

from notifier.__main__ import main
from notifier.twilio_numbers import check_numbers


def test_the_console_demo_prints_one_alert_and_sends_nothing(capsys) -> None:
    assert main(["--demo", "--channel", "console"]) == 0
    out = capsys.readouterr().out
    assert out.count("Upper Pines") >= 1
    assert "https://www.recreation.gov/camping/campsites/" in out
    assert "nothing was sent" in out.lower()


def test_the_demo_refuses_a_real_channel_without_the_flag(capsys) -> None:
    assert main(["--demo", "--channel", "sms"]) == 2
    assert "--really-send" in capsys.readouterr().err


class FakeCallerIds:
    def __init__(self, numbers):
        self.numbers = numbers

    def list(self):
        class C:
            def __init__(self, n):
                self.phone_number = n

        return [C(n) for n in self.numbers]


class FakeClient:
    def __init__(self, numbers):
        self.outgoing_caller_ids = FakeCallerIds(numbers)


def test_check_numbers_says_which_numbers_cannot_be_texted_yet() -> None:
    client = FakeClient(["+12075550101", "+12075550102"])
    result = check_numbers(client, ["+12075550101", "+12075550199", "+12075550102"])
    assert result.verified == ("+12075550101", "+12075550102")
    assert result.not_verified == ("+12075550199",)


def test_check_numbers_ignores_formatting_differences() -> None:
    client = FakeClient(["+12075550101"])
    assert check_numbers(client, ["(207) 555-0101"]).verified == ("+12075550101",)


def test_check_numbers_treats_an_empty_setting_as_not_set(monkeypatch, capsys) -> None:
    """An empty TWILIO_ACCOUNT_SID in .env used to send a request with a blank account."""
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "x")
    assert main(["--check-numbers", "+12075550100"]) == 2
    assert "TWILIO_ACCOUNT_SID is not set" in capsys.readouterr().err


def test_check_numbers_prints_one_line_when_twilio_fails(monkeypatch, capsys) -> None:
    class Broken:
        def __init__(self, *a, **k) -> None:
            self.outgoing_caller_ids = self

        def list(self):
            raise RuntimeError("HTTP 404 /Accounts//OutgoingCallerIds.json")

    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "token")
    monkeypatch.setattr("twilio.rest.Client", Broken)
    assert main(["--check-numbers", "+12075550100"]) == 2
    err = capsys.readouterr().err
    assert "could not read the Twilio verified numbers" in err
    assert "Traceback" not in err and len(err.strip().splitlines()) == 1
