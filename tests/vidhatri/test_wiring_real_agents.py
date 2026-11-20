"""The app runs the real agents that exist (app/wiring.py): which ones, how the Notifier finds a
phone number, and the whole chain Reader -> Planner -> Safety -> Reviewer on real trail data."""

from __future__ import annotations

from datetime import timedelta

from orch_helpers import REF, start_on_time, to_awaiting_confirmation, to_plan_ready
from test_checkpoint_and_real_agents import at

from agents.checkin import CheckInMonitor, MemoryStore
from agents.planner import TripPlanner
from agents.reader import ConfirmationReader
from app.wiring import build_runtime
from notifier.errors import ChannelError
from notifier.sent_log import InMemorySentLog
from notifier.service import Notifier
from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.adapters import CheckInAdapter, ReviewerAdapter, SafetyAdapter
from orchestrator.directory import UserStoreDirectory
from orchestrator.stores import InMemoryUserStore

S = TripStatus
OFF = {"SCHEDULER": "off"}
TWILIO = {
    "TWILIO_ACCOUNT_SID": "ACtest",
    "TWILIO_AUTH_TOKEN": "token",
    "TWILIO_FROM_NUMBER": "+15005550006",
}
SMTP = {
    "SMTP_HOST": "smtp.example.com",
    "SMTP_USER": "u",
    "SMTP_PASSWORD": "p",
    "SMTP_FROM": "trailmate@example.com",
}


class FakeChannel:
    def __init__(self, name: str, fail: bool = False) -> None:
        self.name, self.fail = name, fail
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        if self.fail:
            raise ChannelError("down")
        self.sent.append((to, text))
        return f"{self.name}-{len(self.sent)}"


# ---- which agents are real ------------------------------------------------------------------
def test_by_default_the_reader_planner_and_safety_are_real(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    status = build_runtime(OFF).status()
    assert status["stub_agents"] == ["monitor", "notifier", "conditions"]
    assert status["alerts_reach_people"] is False and status["alert_channels"] == []


def test_agents_stub_keeps_the_old_demo():
    status = build_runtime({**OFF, "AGENTS": "stub"}).status()
    assert set(status["stub_agents"]) == {
        "monitor",
        "notifier",
        "reader",
        "conditions",
        "planner",
        "safety",
    }


def test_a_text_channel_makes_the_notifier_real_and_alerts_reach_people(tmp_path):
    env = {**OFF, **TWILIO, "NOTIFIER_LOG_PATH": str(tmp_path / "sub" / "sent.db")}
    status = build_runtime(env).status()
    assert "notifier" not in status["stub_agents"]
    assert status["alerts_reach_people"] is True
    assert status["alert_channels"] == ["sms"]
    assert (tmp_path / "sub" / "sent.db").exists()  # the folder is made for it


def test_email_only_is_real_and_counts_as_reaching_people(tmp_path):
    env = {**OFF, **SMTP, "NOTIFIER_LOG_PATH": str(tmp_path / "sent.db")}
    status = build_runtime(env).status()
    assert status["alert_channels"] == ["email"]
    assert status["alerts_reach_people"] is True  # email is the demo channel (#83)
    assert "notifier" not in status["stub_agents"]


def test_a_half_set_up_channel_is_not_used():
    status = build_runtime({**OFF, "TWILIO_ACCOUNT_SID": "ACtest"}).status()
    assert status["alert_channels"] == [] and "notifier" in status["stub_agents"]


def test_the_late_hiker_alert_and_the_campsite_alert_use_the_same_real_notifier(
    tmp_path,
):
    from app.wiring import ConsoleNotifier

    real = build_runtime({**OFF, **TWILIO, "NOTIFIER_LOG_PATH": str(tmp_path / "s.db")})
    agents = real.orch.agents
    assert isinstance(agents.notifier, Notifier)
    assert agents.checkin.monitor.notifier is agents.notifier
    none = build_runtime(OFF).orch.agents
    assert isinstance(none.checkin.monitor.notifier, ConsoleNotifier)  # nothing is sent


def test_live_conditions_are_opt_in(monkeypatch):
    assert "conditions" in build_runtime(OFF).status()["stub_agents"]
    status = build_runtime({**OFF, "CONDITIONS_SOURCE": "live"}).status()
    assert "conditions" not in status["stub_agents"]


# ---- how the Notifier finds a phone number --------------------------------------------------
def test_the_directory_finds_a_contact_by_id_and_the_hiker_by_user_id():
    users = InMemoryUserStore()
    users.save("u-1", fakes.make_profile(), fakes.make_contacts(1))
    directory = UserStoreDirectory(users)
    assert directory.lookup("contact-1").name == "Mom"  # an emergency contact
    assert directory.lookup("user-1").role == "self"  # the user's own contact id
    assert directory.lookup("nobody") is None


def test_a_user_id_finds_the_own_contact_even_when_its_id_differs():
    """The real Intake names the own contact `<user>-self`; the Check-in reminder uses the user id."""
    users = InMemoryUserStore()
    me = fakes.make_contacts(0)[0].model_copy(update={"contact_id": "u-9-self"})
    users.save("u-9", None, [me])
    assert UserStoreDirectory(users).lookup("u-9-self").name == "Alex"
    assert UserStoreDirectory(users).lookup("u-9").contact_id == "u-9-self"


def test_a_late_hiker_reaches_the_emergency_contact_and_the_hiker_gets_the_reminder():
    sms = FakeChannel("sms")
    users = InMemoryUserStore()
    notifier = Notifier(UserStoreDirectory(users), {"sms": sms}, InMemorySentLog())
    monitor = CheckInMonitor(notifier, MemoryStore())
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(), checkin=CheckInAdapter(monitor)
    )
    orch = Orchestrator(agents, users=users, clock=lambda: fakes.NOW)
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at
    at(orch, expected + timedelta(minutes=2))
    orch.tick_checkins()
    assert [to for to, _ in sms.sent] == ["+12075550100"]  # the hiker's own reminder
    at(orch, expected + timedelta(hours=3))
    orch.tick_checkins()
    assert "+12075550101" in [to for to, _ in sms.sent]  # Mom is alerted
    assert orch.get("t-1").check_ins[REF].status == "escalated"


def test_when_every_channel_is_down_the_alert_is_retried_not_lost():
    sms = FakeChannel("sms", fail=True)
    users = InMemoryUserStore()
    notifier = Notifier(UserStoreDirectory(users), {"sms": sms}, InMemorySentLog())
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(),
        checkin=CheckInAdapter(CheckInMonitor(notifier, MemoryStore())),
    )
    orch = Orchestrator(agents, users=users, clock=lambda: fakes.NOW)
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at
    at(orch, expected + timedelta(hours=3))
    orch.tick_checkins()
    assert orch.get("t-1").check_ins[REF].status == "overdue"  # nobody told yet
    sms.fail = False
    at(orch, expected + timedelta(hours=3, minutes=1))
    orch.tick_checkins()
    assert orch.get("t-1").check_ins[REF].status == "escalated"
    assert "+12075550101" in [to for to, _ in sms.sent]


# ---- the whole chain on real trail data -----------------------------------------------------
def _real_chain(monkeypatch, conditions=None):
    monkeypatch.delenv(
        "ANTHROPIC_API_KEY", raising=False
    )  # the Reader's backup rules read
    parts = {
        "reader": ConfirmationReader(),
        "planner": TripPlanner(),
        "safety": SafetyAdapter(),
        "reviewer": ReviewerAdapter(),
    }
    if conditions is not None:
        parts["conditions"] = conditions
    return Orchestrator(make_stub_agents(**parts), clock=lambda: fakes.NOW)


def test_booking_email_to_an_approved_plan_with_the_real_agents(monkeypatch):
    orch = _real_chain(monkeypatch)
    trip = to_awaiting_confirmation(orch)
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.pending.fields["site_name"] == "031"
    assert "Confirmation number" in trip.pending.source_text["campground_id"]
    trip = orch.confirm("t-1", list(fakes.ALL_FIELDS))
    assert trip.status == S.PLAN_READY and trip.escalation is None
    assert trip.safety.status == "pass"
    assert all(2 <= len(d.hikes) <= 3 for d in trip.plan.days)
    assert trip.review.verdict == "approved"


def test_a_storm_forecast_makes_the_real_safety_checker_flag_the_plan(monkeypatch):
    from orchestrator.stubs import StubConditions

    orch = _real_chain(monkeypatch, StubConditions(storm=True))
    to_awaiting_confirmation(orch)
    trip = orch.confirm("t-1", list(fakes.ALL_FIELDS))
    assert trip.status != S.PLAN_READY  # never approved on a storm day


def test_safety_never_passes_a_day_with_no_conditions_and_says_so_in_words():
    result = SafetyAdapter().check(
        fakes.make_plan(), [], fakes.make_profile(), fakes.NOW
    )
    assert result.status == "flag"
    assert [r.rule_id for r in result.rule_results if not r.passed] == ["data_fresh"]
    assert result.explanation == "We have no weather data for Fri Dec 4 yet."


def test_a_flag_names_the_trail_in_words_not_by_its_id():
    """Supriya, #73: "Snow Creek Trail", not "yose-snow-creek". The names come from the same trails
    the adapter checked with (not a second copy of trails.csv), so a renamed trail shows."""
    from dataclasses import replace

    from agents.safety import load_trails

    trails = load_trails()
    trails["yose-snow-creek"] = replace(
        trails["yose-snow-creek"], name="Snow Creek Test"
    )
    plan = fakes.make_plan()
    day = plan.days[0]
    hike = day.hikes[0].model_copy(
        update={"trail_id": "yose-snow-creek", "name": "Snow Creek Trail"}
    )
    plan = plan.model_copy(
        update={"days": (day.model_copy(update={"hikes": (hike,)}),)}
    )
    beginner = fakes.make_profile("beginner", "rarely").model_copy(
        update={"recent_longest_miles": 1, "recent_climb_ft": 50}
    )
    conditions = [fakes.make_conditions(day.date, "yose", fakes.NOW)]
    result = SafetyAdapter(trails).check(plan, conditions, beginner, fakes.NOW)
    assert result.status == "flag"
    assert "Snow Creek Test on Fri Dec 4" in result.explanation
    assert "yose-snow-creek" not in result.explanation
