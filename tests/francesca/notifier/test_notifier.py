"""The Notifier: opening alerts and safety messages, with fallback, quiet hours and no repeats."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest

from notifier import NotifyFailed
from notifier.sent_log import InMemorySentLog
from notifier.service import Notifier
from tests.francesca.notifier.notifier_helpers import (
    QUIET,
    T0,
    FakeChannel,
    make_contact,
    make_opening,
    make_watch,
)

LINK = "https://www.recreation.gov/camping/campsites/100"


class Directory:
    def __init__(self, *contacts) -> None:
        self.by_ref = {c.contact_id: c for c in contacts}

    def lookup(self, ref):
        return self.by_ref.get(ref)


def build(contact=None, sms=None, email=None, writer=None):
    sms = sms or FakeChannel("sms")
    email = email or FakeChannel("email")
    kw = {"writer": writer} if writer else {}
    n = Notifier(
        Directory(contact or make_contact()),
        {"sms": sms, "email": email},
        InMemorySentLog(),
        **kw,
    )
    return n, sms, email


def test_an_opening_alert_goes_by_sms_with_the_link_added_by_code() -> None:
    n, sms, email = build()
    alert = n.notify_opening(make_opening(), make_watch(), T0)
    assert alert.kind == "campsite_opening" and alert.channel == "sms"
    assert alert.link == LINK and alert.body.endswith(LINK)
    assert "Upper Pines" in alert.body and "Nov 20" in alert.body
    assert sms.sent[0][0] == "+12075550101" and sms.sent[0][1] == alert.body
    assert email.sent == []
    assert (
        alert.recipient_ref == "c-self"
        and alert.related_id == "w1|100|2026-11-20|2026-11-22"
    )
    assert alert.provenance.source and alert.provenance.fetched_at == T0


def test_the_key_includes_first_seen_at_like_the_orchestrator_event_id() -> None:
    n, *_ = build()
    alert = n.notify_opening(make_opening(), make_watch(), T0)
    assert alert.idempotency_key == f"w1|100|2026-11-20|2026-11-22|{T0.isoformat()}"


def test_the_same_opening_is_never_sent_twice() -> None:
    n, sms, email = build()
    first = n.notify_opening(make_opening(), make_watch(), T0)
    again = n.notify_opening(make_opening(), make_watch(), T0 + timedelta(minutes=5))
    assert again == first and len(sms.sent) == 1 and email.sent == []


def test_a_reopened_site_alerts_again() -> None:
    n, sms, _ = build()
    n.notify_opening(make_opening(), make_watch(), T0)
    later = T0 + timedelta(hours=3)
    n.notify_opening(make_opening(first_seen_at=later), make_watch(), later)
    assert len(sms.sent) == 2


def test_sms_failure_falls_back_to_email_and_both_attempts_are_logged() -> None:
    n, _sms, email = build(sms=FakeChannel("sms", fail="30008"))
    alert = n.notify_opening(make_opening(), make_watch(), T0)
    assert alert.channel == "email" and len(email.sent) == 1
    assert email.sent[0][2] == "Campsite open: Upper Pines site 100, Nov 20-22"
    rows = n.history("c-self")
    assert sorted((r.channel, r.status) for r in rows) == [
        ("email", "sent"),
        ("sms", "failed"),
    ]


def test_when_every_channel_fails_it_raises_and_nothing_is_marked_sent() -> None:
    n, *_ = build(
        sms=FakeChannel("sms", fail="x"), email=FakeChannel("email", fail="y")
    )
    with pytest.raises(NotifyFailed):
        n.notify_opening(make_opening(), make_watch(), T0)
    # A later try (the next poll) is allowed to send.
    n2 = n
    n2.channels["sms"] = FakeChannel("sms")
    assert n2.notify_opening(make_opening(), make_watch(), T0).channel == "sms"


def test_quiet_hours_send_a_campsite_alert_by_email_right_away() -> None:
    n, sms, email = build()
    night = datetime(2026, 11, 21, 8, 0, tzinfo=T0.tzinfo)  # 00:00 in Los Angeles
    alert = n.notify_opening(make_opening(), make_watch(quiet_hours=QUIET), night)
    assert alert.channel == "email" and sms.sent == [] and len(email.sent) == 1


def test_quiet_hours_without_an_email_hold_the_alert_and_say_so() -> None:
    n, sms, email = build(contact=make_contact(email=None))
    night = datetime(2026, 11, 21, 8, 0, tzinfo=T0.tzinfo)
    with pytest.raises(NotifyFailed, match="^alert held: quiet hours"):
        n.notify_opening(make_opening(), make_watch(quiet_hours=QUIET), night)
    assert sms.sent == [] and email.sent == []


def test_a_contact_with_no_phone_or_email_is_not_reported_as_held() -> None:
    """The Orchestrator tells the user "quiet hours" for any message starting "alert held"
    (PR #67), so that prefix must belong to the quiet-hours case only."""
    # `Contact` itself refuses a contact with neither, so skip its check to reach the branch.
    empty = make_contact().model_copy(update={"phone": None, "email": None})
    n, sms, email = build(contact=empty)
    with pytest.raises(NotifyFailed) as err:
        n.notify_opening(make_opening(), make_watch(), T0)
    assert not str(err.value).startswith("alert held")
    assert sms.sent == [] and email.sent == []


def test_a_contact_with_no_phone_gets_email() -> None:
    n, *_ = build(contact=make_contact(phone=None))
    assert n.notify_opening(make_opening(), make_watch(), T0).channel == "email"


def test_an_unknown_contact_fails_loudly() -> None:
    n, *_ = build()
    with pytest.raises(NotifyFailed, match="contact"):
        n.notify_opening(make_opening(), make_watch(contact_ref="nobody"), T0)


@dataclass(frozen=True)
class Msg:  # same shape as agents.checkin.monitor.Message
    kind: str
    recipient_ref: str
    body: str
    related_id: str
    idempotency_key: str
    created_at: datetime


def late(**kw) -> Msg:
    base = {
        "kind": "late_hiker",
        "recipient_ref": "c-mom",
        "body": "Alex has not checked in. Please call.",
        "related_id": "hike-1",
        "idempotency_key": "late_hiker|hike-1|c-mom|t",
        "created_at": T0,
    }
    base.update(kw)
    return Msg(**base)


def test_a_late_hiker_alert_goes_on_every_channel_even_at_night() -> None:
    mom = make_contact("c-mom", role="emergency")
    n, sms, email = build(contact=mom)
    n.send(late(created_at=datetime(2026, 11, 21, 8, 0, tzinfo=T0.tzinfo)))
    assert len(sms.sent) == 1 and len(email.sent) == 1
    assert sms.sent[0][1] == "Alex has not checked in. Please call."
    assert email.sent[0][2].startswith("Kaeru")


def test_a_late_hiker_alert_is_not_sent_twice_on_a_repeat() -> None:
    n, sms, email = build(contact=make_contact("c-mom", role="emergency"))
    n.send(late())
    n.send(late())
    assert len(sms.sent) == 1 and len(email.sent) == 1


def test_a_retry_only_resends_the_channel_that_failed() -> None:
    sms = FakeChannel("sms", fail="down")
    n, _, email = build(contact=make_contact("c-mom", role="emergency"), sms=sms)
    n.send(late())  # sms fails, email works: not an error
    sms.fail = None
    n.send(late())
    assert len(sms.sent) == 1 and len(email.sent) == 1


def test_a_safety_alert_that_reaches_nobody_raises() -> None:
    n, *_ = build(
        contact=make_contact("c-mom", role="emergency"),
        sms=FakeChannel("sms", fail="x"),
        email=FakeChannel("email", fail="y"),
    )
    with pytest.raises(NotifyFailed):
        n.send(late())


def test_a_phone_only_contact_cannot_be_alerted_when_sms_is_off_and_it_says_who() -> (
    None
):
    """Email is the only live channel (#84). An emergency contact with a phone but no email must
    fail loudly, naming the contact reference, never the phone number."""
    mom = make_contact("c-mom", email=None, role="emergency")
    n = Notifier(Directory(mom), {"email": FakeChannel("email")}, InMemorySentLog())
    with pytest.raises(NotifyFailed) as err:
        n.send(late())
    assert "c-mom" in str(err.value)
    assert "+12075550101" not in str(err.value)
    assert n.history("c-mom")[0].status == "failed"  # the failed try is on record


def test_a_safety_alert_for_an_unknown_contact_raises() -> None:
    n, *_ = build()
    with pytest.raises(NotifyFailed):
        n.send(late(recipient_ref="ghost"))


def test_the_log_keeps_no_phone_numbers_or_email_addresses_or_message_text() -> None:
    n, *_ = build(contact=make_contact("c-mom", role="emergency"))
    n.send(late())
    blob = repr(n.log.__dict__)
    for private in ("+1207", "example.com", "has not checked in"):
        assert private not in blob


def test_the_alert_history_lists_what_was_sent_newest_first() -> None:
    n, *_ = build()
    n.notify_opening(make_opening(), make_watch(), T0)
    later = T0 + timedelta(hours=3)
    n.notify_opening(make_opening(first_seen_at=later), make_watch(), later)
    rows = n.history("c-self")
    assert len(rows) == 2 and rows[0].created_at > rows[1].created_at
    assert {r.kind for r in rows} == {"campsite_opening"}


def test_nothing_the_user_reads_says_trailmate() -> None:
    """The app is called Kaeru (the rename, #103): subjects, the message text and the default."""
    from notifier.service import SAFETY_SUBJECTS
    from notifier.writer import TemplateWriter

    assert all(s.startswith("Kaeru") for s in SAFETY_SUBJECTS.values())
    text = TemplateWriter().write(make_opening(), "Thanksgiving trip")
    assert text.startswith("Kaeru:") and "TrailMate" not in text
