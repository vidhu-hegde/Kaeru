"""Start-time check: with email as the only alert channel, a contact with no email cannot be
reached by a late-hiker alert. The page warns about each such contact, and Start is refused when
none of them has an email."""

from __future__ import annotations

import pytest
from orch_helpers import start_on_time
from test_wiring_real_agents import OFF, SMTP, TWILIO

from app.wiring import build_runtime
from orchestrator import Orchestrator, TripStatus, WrongStatus, fakes, make_stub_agents
from orchestrator.api_view import trip_view
from orchestrator.service import NO_CONTACT_EMAIL
from orchestrator.stores import InMemoryUserStore


def _plan_ready(*, require: bool, emails: dict[str, str | None]):
    """A plan-ready trip whose emergency contacts (Mom, Sam) have the given emails."""
    users = InMemoryUserStore()
    orch = Orchestrator(
        make_stub_agents(),
        clock=lambda: fakes.NOW,
        users=users,
        require_contact_email=require,
    )
    orch.create_trip("t-1", user_id="user-1")
    orch.handle_intake("t-1", "hello")
    orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    orch.confirm("t-1", list(fakes.ALL_FIELDS))
    contacts = [
        c.model_copy(update={"email": emails.get(c.name)})
        for c in fakes.make_contacts(2)
    ]
    orch.update_profile("user-1", orch.get("t-1").profile, contacts)
    assert orch.get("t-1").status == TripStatus.PLAN_READY
    return orch


def _view(orch):
    trip = orch.get("t-1")
    when = trip.plan.days[0].hikes[0].start_time  # a hike only starts on its own day
    orch.clock = lambda: when
    return trip_view(
        trip,
        orch.clock(),
        contact_warnings=orch.contact_warnings(trip),
        start_blocked=orch.email_blocks_start(trip),
    )


def test_no_contact_has_an_email_so_start_is_refused_and_each_contact_is_named():
    orch = _plan_ready(require=True, emails={})
    with pytest.raises(WrongStatus, match="would reach nobody"):
        start_on_time(orch)
    assert str(NO_CONTACT_EMAIL).startswith("None of your emergency contacts")
    assert orch.get("t-1").status == TripStatus.PLAN_READY  # nothing started
    view = _view(orch)
    assert view["contact_warnings"] == [
        "Mom has no email address, so a late-hiker alert cannot reach them.",
        "Sam has no email address, so a late-hiker alert cannot reach them.",
    ]
    assert "start_hike" not in view["allowed_actions"]  # the page offers no Start


def test_one_contact_with_an_email_is_enough_to_start_and_the_other_is_named():
    orch = _plan_ready(require=True, emails={"Mom": "mom@example.com"})
    view = _view(orch)
    assert view["contact_warnings"] == [
        "Sam has no email address, so a late-hiker alert cannot reach them."
    ]
    assert "start_hike" in view["allowed_actions"]
    assert start_on_time(orch).status == TripStatus.HIKE_ACTIVE


def test_every_contact_with_an_email_gives_no_warning():
    orch = _plan_ready(
        require=True, emails={"Mom": "mom@example.com", "Sam": "sam@example.com"}
    )
    assert _view(orch)["contact_warnings"] == []
    assert start_on_time(orch).status == TripStatus.HIKE_ACTIVE


def test_without_a_real_email_channel_nothing_is_checked():
    orch = _plan_ready(require=False, emails={})
    view = _view(orch)
    assert view["contact_warnings"] == []
    assert "start_hike" in view["allowed_actions"]
    assert start_on_time(orch).status == TripStatus.HIKE_ACTIVE


def test_a_contact_missing_from_the_user_store_counts_as_having_no_email():
    orch = _plan_ready(require=True, emails={"Mom": "mom@example.com"})
    orch.users.delete("user-1")
    assert orch.contacts_without_email(orch.get("t-1")) == ["Mom", "Sam"]


def test_the_checks_are_on_only_when_email_is_the_only_real_channel(tmp_path):
    log = {"NOTIFIER_LOG_PATH": str(tmp_path / "sent.db")}
    assert build_runtime({**OFF, **SMTP, **log}).orch.require_contact_email is True
    assert (
        build_runtime(OFF).orch.require_contact_email is False
    )  # alerts go to the log
    both = build_runtime({**OFF, **SMTP, **TWILIO, **log})
    assert (
        both.orch.require_contact_email is False
    )  # a text can reach a phone-only contact
