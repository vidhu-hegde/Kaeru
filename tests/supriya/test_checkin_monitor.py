"""Check-in Monitor tests.

The first part is the proposal's "10 timed check-in tests" (target: 10 of 10 fire correctly,
0 false alerts). Each scenario runs a fake clock minute by minute and records every message
the monitor hands to a fake Notifier. The rest are unit tests for the edges.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

import pytest

from agents.checkin import (
    CheckInError,
    CheckInMonitor,
    Contact,
    HikeDetails,
    Message,
    grace_for,
    hike_ref_for,
)
from agents.checkin.messages import clock

PDT = timezone(timedelta(hours=-7))
EDT = timezone(timedelta(hours=-4))
MOM = Contact("contact-mom", "Mom")
SAM = Contact("contact-sam", "Sam")
HIKE = hike_ref_for("2027-07-15", "yose-mist-vernal")


def t(hour: int, minute: int = 0, tz: timezone = PDT) -> datetime:
    return datetime(2027, 7, 15, hour, minute, tzinfo=tz)


BACK, START, FIRST_TICK = t(15), t(12), t(12, 1)

DETAILS = HikeDetails(
    hiker_name="Alex",
    trail_name="Mist Trail to top of Vernal Fall",
    park_name="Yosemite",
    trailhead="Happy Isles trailhead",
    start_time=t(12),
)


@dataclass
class FakeNotifier:
    sent: list[Message] = field(default_factory=list)

    def send(self, message: Message) -> None:
        self.sent.append(message)

    def of(self, kind: str) -> list[Message]:
        return [m for m in self.sent if m.kind == kind]


def start(
    monitor: CheckInMonitor,
    *,
    back: datetime = BACK,
    grace: int = 60,
    contacts: tuple[Contact, ...] = (MOM, SAM),
    now: datetime = START,
) -> None:
    monitor.start_hike(
        trip_id="trip-1",
        hike_ref=HIKE,
        hiker_ref="hiker-alex",
        expected_return_at=back,
        contacts=contacts,
        details=DETAILS,
        now=now,
        grace_minutes=grace,
    )


def run_clock(
    monitor: CheckInMonitor,
    until: datetime,
    actions: dict[datetime, object] | None = None,
    begin: datetime = FIRST_TICK,
    step: timedelta = timedelta(minutes=1),
) -> None:
    """Tick every minute from `begin` to `until`. An action at a minute runs before its tick."""
    actions = actions or {}
    now = begin
    while now <= until:
        if now in actions:
            actions[now](now)  # type: ignore[operator]
        monitor.tick(now)
        now += step


# ---- The 10 timed scenarios (Nov 26 test) ----------------------------------------------
# Planned return 3:00 pm, grace 60 min, so contacts are alerted at 4:00 pm unless the hiker
# checks in first. Clock runs to 6:00 pm.


@dataclass(frozen=True)
class Expect:
    reminders: int
    late_alerts: int  # one per contact alerted
    all_clears: int
    alert_time: datetime | None = None  # when contacts were alerted


def check(n: FakeNotifier, e: Expect) -> None:
    assert len(n.of("checkin_reminder")) == e.reminders
    assert len(n.of("late_hiker")) == e.late_alerts
    assert len(n.of("all_clear")) == e.all_clears
    if e.alert_time:
        assert {m.created_at for m in n.of("late_hiker")} == {e.alert_time}
    keys = [m.idempotency_key for m in n.sent]
    assert len(keys) == len(set(keys)), "a message was sent twice"


def test_01_checks_in_early_no_messages() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(m, t(18), {t(14, 30): lambda now: m.check_in(HIKE, now)})
    check(n, Expect(0, 0, 0))


def test_02_checks_in_during_grace_reminder_only() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(m, t(18), {t(15, 20): lambda now: m.check_in(HIKE, now)})
    check(n, Expect(1, 0, 0))


def test_03_never_checks_in_both_contacts_alerted_once_at_4pm() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(m, t(18))
    check(n, Expect(1, 2, 0, alert_time=t(16)))
    assert {msg.recipient_ref for msg in n.of("late_hiker")} == {
        "contact-mom",
        "contact-sam",
    }


def test_04_checks_in_after_alert_contacts_get_all_clear() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(m, t(18), {t(16, 30): lambda now: m.check_in(HIKE, now)})
    check(n, Expect(1, 2, 2, alert_time=t(16)))


def test_05_extends_early_then_checks_in_no_alert() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(
        m,
        t(18),
        {
            t(14): lambda now: m.extend(HIKE, t(17), now),
            t(16, 30): lambda now: m.check_in(HIKE, now),
        },
    )
    check(n, Expect(0, 0, 0))


def test_06_extends_while_late_new_deadline_is_used() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(m, t(18), {t(15, 30): lambda now: m.extend(HIKE, t(16, 30), now)})
    # reminder at 3:00 for the old time, reminder at 4:30 for the new one, alert at 5:30
    check(n, Expect(2, 2, 0, alert_time=t(17, 30)))


def test_07_one_contact_gets_one_alert() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m, contacts=(MOM,))
    run_clock(m, t(18))
    check(n, Expect(1, 1, 0, alert_time=t(16)))


def test_08_no_grace_period_alerts_at_planned_return() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m, grace=0)
    run_clock(m, t(18))
    check(n, Expect(1, 2, 0, alert_time=t(15)))


def test_09_time_zones_server_ticks_in_utc_for_an_acadia_hike() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m, back=t(15, tz=EDT), now=t(12, tz=EDT))
    utc = UTC
    run_clock(m, t(18, tz=EDT).astimezone(utc), begin=t(12, 1, tz=EDT).astimezone(utc))
    check(n, Expect(1, 2, 0, alert_time=t(16, tz=EDT)))


def test_10_checks_in_one_minute_before_the_alert_no_false_alarm() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    run_clock(m, t(18), {t(15, 59): lambda now: m.check_in(HIKE, now)})
    check(n, Expect(1, 0, 0))


# ---- Unit tests ------------------------------------------------------------------------
def test_missed_ticks_still_alert_once_when_the_server_comes_back() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    m.tick(t(14))
    m.tick(t(17, 45))  # server was down 2:00-5:45
    m.tick(t(17, 46))
    check(n, Expect(1, 2, 0, alert_time=t(17, 45)))


def test_status_moves_pending_overdue_escalated_checked_in() -> None:
    m = CheckInMonitor(FakeNotifier())
    start(m)
    assert m.store.get(HIKE).status == "pending"  # type: ignore[union-attr]
    m.tick(t(15, 1))
    assert m.store.get(HIKE).status == "overdue"  # type: ignore[union-attr]
    m.tick(t(16))
    assert m.store.get(HIKE).status == "escalated"  # type: ignore[union-attr]
    done = m.check_in(HIKE, t(16, 10))
    assert done.status == "checked_in" and done.checked_in_at == t(16, 10)


def test_pressing_im_back_twice_is_harmless() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    m.tick(t(16))
    m.check_in(HIKE, t(16, 5))
    m.check_in(HIKE, t(16, 6))
    assert len(n.of("all_clear")) == 2  # once per contact, not twice


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"contacts": ()}, "emergency contact"),
        ({"contacts": (MOM, SAM, Contact("c3", "Kim"))}, "at most 2"),
        ({"back": t(11)}, "future"),
        ({"grace": -1}, "negative"),
        ({"back": datetime(2027, 7, 15, 15)}, "time zone"),
    ],
)
def test_start_hike_refuses_bad_input(kwargs: dict[str, object], match: str) -> None:
    with pytest.raises(CheckInError, match=match):
        start(CheckInMonitor(FakeNotifier()), **kwargs)  # type: ignore[arg-type]


def test_cannot_start_the_same_hike_twice() -> None:
    m = CheckInMonitor(FakeNotifier())
    start(m)
    with pytest.raises(CheckInError, match="already started"):
        start(m)


def test_cannot_extend_after_contacts_were_alerted() -> None:
    m = CheckInMonitor(FakeNotifier())
    start(m)
    m.tick(t(16))
    with pytest.raises(CheckInError, match="escalated"):
        m.extend(HIKE, t(19), t(16, 5))


def test_unknown_hike_is_an_error() -> None:
    with pytest.raises(CheckInError, match="no hike started"):
        CheckInMonitor(FakeNotifier()).check_in("nope", t(12))


def test_forget_trip_deletes_its_check_ins() -> None:
    m = CheckInMonitor(FakeNotifier())
    start(m)
    assert m.forget_trip("trip-1") == 1
    assert m.store.get(HIKE) is None


# ---- Message wording -------------------------------------------------------------------
def test_late_alert_has_the_plan_and_never_promises_rescue() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    m.tick(t(16))
    body = n.of("late_hiker")[0].body
    for part in (
        "Mom",
        "Alex",
        "3:00 pm",
        "Thu Jul 15",
        "Mist Trail",
        "Happy Isles",
        "12:00 pm",
    ):
        assert part in body
    assert "TrailMate has not contacted anyone else" in body


def test_reminder_says_when_contacts_will_be_alerted() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    start(m)
    m.tick(t(15))
    (reminder,) = n.of("checkin_reminder")
    assert reminder.recipient_ref == "hiker-alex" and "4:00 pm" in reminder.body
    # Alerts may go by email only (#84), so the reminder must not promise a text.
    assert "alert your emergency contacts" in reminder.body
    assert "text your" not in reminder.body


@pytest.mark.parametrize(
    ("hour", "minute", "text"),
    [(0, 5, "12:05 am"), (12, 0, "12:00 pm"), (15, 7, "3:07 pm")],
)
def test_clock(hour: int, minute: int, text: str) -> None:
    assert clock(t(hour, minute)) == text


# ---- Shared format ---------------------------------------------------------------------
def test_contract_fields_match_check_in() -> None:
    # schemas/ exists on main as an empty folder, so look for the real module.
    contract = pytest.importorskip(
        "schemas.check_in", reason="schemas/ not on this branch yet (PR #4)"
    )
    m = CheckInMonitor(FakeNotifier())
    start(m)
    m.tick(t(16))
    record = m.store.get(HIKE)
    assert record is not None
    result = contract.CheckIn(**record.contract_fields(t(16)))
    assert result.status == "escalated"


# ---- Grace period by hike length -------------------------------------------------------
@pytest.mark.parametrize(
    ("back", "grace"),
    [
        (t(13), 60),  # 1 hour hike
        (t(15), 60),  # exactly 3 hours: still a short hike
        (t(15, 1), 120),  # just over 3 hours
        (t(18), 120),  # 6 hours
    ],
)
def test_grace_depends_on_hike_length(back: datetime, grace: int) -> None:
    assert grace_for(t(12), back) == grace
    m = CheckInMonitor(FakeNotifier())
    m.start_hike(
        trip_id="trip-1",
        hike_ref=HIKE,
        hiker_ref="hiker-alex",
        expected_return_at=back,
        contacts=(MOM,),
        details=DETAILS,  # started 12:00 pm
        now=t(12),
    )
    assert m.store.get(HIKE).grace_minutes == grace  # type: ignore[union-attr]


def test_long_hike_alerts_two_hours_after_planned_return() -> None:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    m.start_hike(
        trip_id="trip-1",
        hike_ref=HIKE,
        hiker_ref="hiker-alex",
        expected_return_at=t(17),  # 5-hour hike
        contacts=(MOM, SAM),
        details=DETAILS,
        now=t(12),
    )
    run_clock(m, t(20))
    check(n, Expect(1, 2, 0, alert_time=t(19)))


# ---- Alert by sunset at the latest (review on #12) -------------------------------------
FIVE_PM = t(17)


def start_long(
    sunset: datetime, back: datetime = FIVE_PM
) -> tuple[CheckInMonitor, FakeNotifier]:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    m.start_hike(
        trip_id="trip-1",
        hike_ref=HIKE,
        hiker_ref="hiker-alex",
        expected_return_at=back,  # 5-hour hike from 12:00: grace 120 min, so 7:00 pm
        contacts=(MOM,),
        details=DETAILS,
        now=t(12),
        sunset=sunset,
    )
    return m, n


def test_alert_comes_at_sunset_when_that_is_before_the_grace_period_ends() -> None:
    m, n = start_long(sunset=t(18, 15))
    run_clock(m, t(20))
    check(n, Expect(1, 1, 0, alert_time=t(18, 15)))
    assert (
        "6:15 pm" in n.of("checkin_reminder")[0].body
    )  # the reminder gives the real time


def test_sunset_after_the_grace_period_changes_nothing() -> None:
    m, n = start_long(sunset=t(20, 20))
    run_clock(m, t(21))
    check(n, Expect(1, 1, 0, alert_time=t(19)))


def test_never_alert_before_the_planned_return_even_after_sunset() -> None:
    # A plan back after sunset shouldn't pass Safety, but if it happens, alert at the return.
    m, n = start_long(sunset=t(16), back=t(17))
    run_clock(m, t(20))
    check(n, Expect(1, 1, 0, alert_time=t(17)))


def test_sunset_must_have_a_time_zone() -> None:
    with pytest.raises(CheckInError, match="time zone"):
        start_long(sunset=datetime(2027, 7, 15, 20))


# ---- a failed send never stops the others (#66, found by Francesca) --------------------
class NotifyFailed(Exception):
    """Like the real Notifier's error when nobody could be reached."""


@dataclass
class BrokenFor(FakeNotifier):
    """Fails for the people in `broken` (all of them when `everyone` is set)."""

    broken: set[str] = field(default_factory=set)
    everyone: bool = False

    def send(self, message: Message) -> None:
        if self.everyone or message.recipient_ref in self.broken:
            raise NotifyFailed("no channel reached this person")
        super().send(message)


def test_hikers_reminder_failing_does_not_stop_the_contacts_alert(
    caplog: pytest.LogCaptureFixture,
) -> None:
    n = BrokenFor(broken={"hiker-alex"})
    monitor = CheckInMonitor(n)
    start(monitor)
    run_clock(monitor, t(16))
    assert {m.recipient_ref for m in n.of("late_hiker")} == {
        "contact-mom",
        "contact-sam",
    }
    assert monitor.store.get(HIKE).status == "escalated"
    # Logged without phone numbers or message text.
    assert "checkin_reminder" in caplog.text and "NotifyFailed" in caplog.text
    assert "Alex" not in caplog.text and "Vernal" not in caplog.text


def test_one_contact_failing_does_not_stop_the_other() -> None:
    n = BrokenFor(broken={"contact-mom"})
    monitor = CheckInMonitor(n)
    start(monitor)
    run_clock(monitor, t(16))
    assert [m.recipient_ref for m in n.of("late_hiker")] == ["contact-sam"]
    assert monitor.store.get(HIKE).status == "escalated"


def test_nobody_reached_stays_overdue_and_tries_again_next_minute() -> None:
    n = BrokenFor(everyone=True)
    monitor = CheckInMonitor(n)
    start(monitor)
    run_clock(monitor, t(16, 5))
    assert monitor.store.get(HIKE).status == "overdue"  # not "escalated": nobody knows
    n.everyone = False  # the phone network is back
    monitor.tick(t(16, 6))
    record = monitor.store.get(HIKE)
    assert record.status == "escalated"
    assert len(n.of("late_hiker")) == 2 and len(n.of("checkin_reminder")) == 1
    run_clock(monitor, t(17), begin=t(16, 7))
    assert len(n.of("late_hiker")) == 2  # still never twice


def test_check_in_works_even_if_the_all_clear_fails() -> None:
    n = FakeNotifier()
    monitor = CheckInMonitor(n)
    start(monitor)
    run_clock(monitor, t(16))
    broken = BrokenFor(sent=n.sent, everyone=True)
    monitor.notifier = broken
    assert monitor.check_in(HIKE, t(16, 30)).status == "checked_in"


def test_off_route_is_recorded_even_if_the_warning_fails() -> None:
    monitor = CheckInMonitor(BrokenFor(everyone=True))
    start(monitor)
    record = monitor.off_route(HIKE, t(13), 300, t(13, 5))
    assert record.off_route_since == t(13)
