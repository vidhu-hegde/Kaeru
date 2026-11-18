"""The Notifier plugged into the real Check-in Monitor (Supriya's), with fake channels."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from agents.checkin import CheckInMonitor, Contact, HikeDetails
from notifier.directory import InMemoryDirectory
from notifier.sent_log import InMemorySentLog
from notifier.service import Notifier
from tests.francesca.notifier.notifier_helpers import FakeChannel, make_contact

PDT = timezone(timedelta(hours=-7))


def t(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 7, 15, hour, minute, tzinfo=PDT)


def run_hike(directory_contacts) -> tuple[FakeChannel, FakeChannel]:
    sms, email = FakeChannel("sms"), FakeChannel("email")
    notifier = Notifier(
        InMemoryDirectory(directory_contacts),
        {"sms": sms, "email": email},
        InMemorySentLog(),
    )
    monitor = CheckInMonitor(notifier)
    monitor.start_hike(
        trip_id="trip-1",
        hike_ref="hike-1",
        hiker_ref="hiker-1",
        expected_return_at=t(15),
        contacts=[Contact("contact-mom", "Mom")],
        details=HikeDetails(
            hiker_name="Alex",
            trail_name="Mist Trail",
            park_name="Yosemite",
            trailhead="Happy Isles trailhead",
            start_time=t(12),
        ),
        now=t(12),
    )
    for minute in range(0, 6 * 60, 5):  # 12:00 to 18:00, every 5 minutes
        monitor.tick(t(12) + timedelta(minutes=minute))
    return sms, email


MOM = make_contact("contact-mom", role="emergency")
HIKER = make_contact("hiker-1", phone="+12075550102", email="alex@example.com")


def test_a_late_hiker_alert_from_the_real_monitor_reaches_the_contact_once() -> None:
    sms, email = run_hike([MOM, HIKER])
    to_mom = [m for m in sms.sent if m[0] == MOM.phone]
    assert (
        len(to_mom) == 1 and len(email.sent) == 2
    )  # mom: 1 sms + 1 email; hiker: reminder
    assert "Alex" in to_mom[0][1] and "not contacted anyone else" in to_mom[0][1]
    assert [m[0] for m in sms.sent].count(HIKER.phone) == 1  # the hiker's own reminder


@pytest.mark.xfail(
    strict=True,
    reason="Check-in Monitor stops at the first failed send: if the hiker's reminder fails, "
    "the emergency contacts are never alerted (issue for Supriya)",
)
def test_a_failing_hiker_reminder_must_not_stop_the_emergency_alert() -> None:
    try:
        sms, _ = run_hike(
            [MOM]
        )  # the hiker is not in the directory: the reminder fails
    except Exception:  # noqa: BLE001
        sms = None
    assert sms is not None and any(m[0] == MOM.phone for m in sms.sent)
