"""When a campsite alert cannot be sent, the user is told which site opened and why it was not
sent (held for quiet hours, or a send failure). Before, the message only said "could not send"."""

from __future__ import annotations

import pytest
from test_service_events import opening_event, watching

from orchestrator import EscalationReason, TripStatus, fakes
from orchestrator.agents import AlertHeld, alert_was_held

S = TripStatus


class Raising:
    """A Notifier that raises `error` for every opening."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def notify_opening(self, opening, watch, now):
        raise self.error


def _trip(make, error: Exception):
    orch, _ = watching(make, notifier=Raising(error))
    orch.handle_event(opening_event(opening=fakes.make_opening()))
    return orch.get("t-1")


def test_a_send_failure_names_the_site_and_says_to_check_recreation_gov(make):
    trip = _trip(make, RuntimeError("SMS provider is down"))
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.NOTIFY_FAILED
    assert trip.escalation.details["why"] == "send_failed"
    assert trip.escalation.details["site"]
    assert "The opening was Upper Pines, site" in trip.escalation.message
    assert "check Recreation.gov" in trip.escalation.message
    assert "quiet hours" not in trip.escalation.message


@pytest.mark.parametrize(
    "error",
    [AlertHeld("held"), Exception("alert held: quiet hours and no email address")],
)
def test_a_held_alert_says_it_was_held_for_quiet_hours(make, error):
    trip = _trip(make, error)
    assert trip.escalation.details["why"] == "held_quiet_hours"
    assert "quiet hours" in trip.escalation.message
    assert "The opening was Upper Pines, site" in trip.escalation.message


def test_the_user_can_still_resume_watching(make):
    trip = _trip(make, AlertHeld("held"))
    assert S.WATCHING in trip.escalation.resume_to


def test_the_error_text_never_reaches_the_user(make):
    secret = "+1 555 0100 rejected by provider"
    trip = _trip(make, RuntimeError(secret))
    assert secret not in trip.escalation.message
    assert secret not in str(trip.escalation.details)


def test_what_counts_as_held():
    assert alert_was_held(AlertHeld("x"))
    assert alert_was_held(Exception("alert held: quiet hours and no email address"))
    # Only the quiet-hours case counts: the Notifier once used the same prefix for a contact with
    # no phone or email, which must read as "could not send" (Francesca, #67 and #76).
    assert not alert_was_held(
        Exception("alert held: this contact has no phone or email")
    )
    assert not alert_was_held(RuntimeError("SMS provider is down"))
