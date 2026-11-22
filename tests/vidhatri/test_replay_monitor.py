"""The app's Availability Monitor: saved answers replayed on a clock that moves one step per poll
(`app/replay.py`), wired in by `MONITOR_REPLAY_DIR`. Nothing touches the network."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from test_wiring_real_agents import OFF, SMTP

from app.replay import ReplayMonitor, parse_cancellation
from app.wiring import _notifier, build_runtime
from notifier.sent_log import PostgresSentLog
from notifier.service import Notifier
from orchestrator import Orchestrator, TripStatus, make_stub_agents
from orchestrator.stores import InMemoryUserStore
from orchestrator.stubs import StubIntake
from schemas import Contact, Provenance, Watch

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = ROOT / "data" / "snapshots"
DEMO_WATCH = Watch.model_validate_json(
    (ROOT / "monitor" / "demo_watch.json").read_text(encoding="utf-8")
)
CANCELLATION = "100 2026-11-20 2026-11-22"  # the example in monitor/README.md
NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)


def _monitor(cancellation: str = CANCELLATION, step: float = 5.0) -> ReplayMonitor:
    return ReplayMonitor(
        SNAPSHOTS, step_minutes=step, cancellation=parse_cancellation(cancellation)
    )


def test_the_first_poll_is_a_baseline_and_the_cancellation_shows_up_on_the_second():
    monitor = _monitor()
    assert monitor.cancellation_added
    assert monitor.poll([DEMO_WATCH], NOW) == []  # only learns what is already free
    (opening,) = monitor.poll([DEMO_WATCH], NOW)
    assert opening.campsite_id == "100"
    assert (opening.start_date, opening.end_date) == (
        date(2026, 11, 20),
        date(2026, 11, 22),
    )
    assert "[synthetic]" in opening.provenance.source  # the made-up part is labelled
    assert monitor.poll([DEMO_WATCH], NOW) == []  # never twice


def test_without_a_made_up_cancellation_nothing_new_ever_shows_up():
    monitor = _monitor("")
    assert not monitor.cancellation_added
    for _ in range(3):
        assert monitor.poll([DEMO_WATCH], NOW) == []


def test_a_cancellation_that_makes_no_sense_is_dropped_and_the_app_still_starts(caplog):
    with caplog.at_level(logging.WARNING, logger="trailmate.replay"):
        monitor = _monitor("99999 2026-11-20 2026-11-22")  # no such campsite
    assert not monitor.cancellation_added
    assert "no made-up cancellation added" in caplog.text
    assert parse_cancellation("nonsense") is None and parse_cancellation("") is None


def test_a_month_with_no_saved_answer_warns_instead_of_guessing():
    dec = DEMO_WATCH.model_copy(
        update={"start_date": date(2026, 12, 3), "end_date": date(2026, 12, 6)}
    )
    monitor = _monitor()
    assert monitor.poll([dec], NOW) == []
    assert any("data may be out of date" in w for w in monitor.warnings)


def test_the_saved_folder_is_never_written():
    before = sorted(p.name for p in SNAPSHOTS.rglob("*"))
    monitor = _monitor()
    monitor.poll([DEMO_WATCH], NOW)
    monitor.poll([DEMO_WATCH], NOW)
    assert sorted(p.name for p in SNAPSHOTS.rglob("*")) == before


def test_an_empty_folder_is_an_error_not_a_silent_stub(tmp_path):
    with pytest.raises(ValueError, match="no saved availability answers"):
        ReplayMonitor(tmp_path)


# ---- through the Orchestrator and the real Notifier ------------------------------------------
class _Email:
    name = "email"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        self.sent.append((to, text))
        return f"mail-{len(self.sent)}"


def test_a_replayed_cancellation_becomes_exactly_one_email(tmp_path):
    from notifier.sent_log import InMemorySentLog
    from orchestrator.directory import UserStoreDirectory

    me = Contact(
        contact_id="demo-user",
        user_id="demo-user",
        role="self",
        name="Alex",
        email="alex@example.com",
        provenance=Provenance(source="test", fetched_at=NOW),
    )
    users = InMemoryUserStore()
    users.save("demo-user", None, [me])
    email = _Email()
    notifier = Notifier(UserStoreDirectory(users), {"email": email}, InMemorySentLog())
    agents = make_stub_agents(
        intake=StubIntake(watch=DEMO_WATCH, contacts=[me]),
        monitor=_monitor(),
        notifier=notifier,
    )
    orch = Orchestrator(agents, clock=lambda: NOW, users=users)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hi")
    orch.poll_availability()
    assert email.sent == [] and orch.get("t-1").status == TripStatus.WATCHING
    orch.poll_availability()
    assert len(email.sent) == 1 and email.sent[0][0] == "alex@example.com"
    assert orch.get("t-1").status == TripStatus.AWAITING_BOOKING
    orch.poll_availability()
    assert len(email.sent) == 1  # nothing changed: no second alert


# ---- the wiring --------------------------------------------------------------------------------
def test_the_replay_is_on_only_when_a_folder_is_set():
    off = build_runtime(OFF).status()
    assert off["availability"] == "stub" and "monitor" in off["stub_agents"]
    on = build_runtime({**OFF, "MONITOR_REPLAY_DIR": str(SNAPSHOTS)}).status()
    assert on["availability"] == "replay" and "monitor" not in on["stub_agents"]


def test_the_settings_reach_the_monitor():
    runtime = build_runtime(
        {
            **OFF,
            "MONITOR_REPLAY_DIR": str(SNAPSHOTS),
            "MONITOR_REPLAY_STEP_MINUTES": "10",
            "MONITOR_DEMO_CANCELLATION": CANCELLATION,
        }
    )
    monitor = runtime.orch.agents.monitor
    assert monitor.cancellation_added and monitor._step.total_seconds() == 600


# ---- the sent log ------------------------------------------------------------------------------
class _Conn:
    """Stands in for a Postgres connection: keeps every statement, answers nothing."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str, args=None):
        self.statements.append(sql)
        return self


def test_the_notifier_logs_to_postgres_when_there_is_a_connection(tmp_path):
    env = {**SMTP, "NOTIFIER_LOG_PATH": str(tmp_path / "sent.db")}
    users = InMemoryUserStore()
    conn = _Conn()
    notifier, channels = _notifier(env, users, conn)
    assert channels == ["email"] and isinstance(notifier.log, PostgresSentLog)
    assert any(
        "CREATE TABLE IF NOT EXISTS notifier_attempts" in s for s in conn.statements
    )
    assert not (tmp_path / "sent.db").exists()  # no file: nothing to lose on a redeploy
    local, _ = _notifier(env, users, None)
    assert not isinstance(
        local.log, PostgresSentLog
    )  # no database: the SQLite file, as before
