"""Phase 6, the walking skeleton: a cancellation in replayed answers becomes one email.

Replay (saved answers + a fake clock) -> Monitor -> the Orchestrator's poll -> the real Notifier on a
fake email channel. Every hop is checked, and a second poll must not alert again. Nothing is sent
and nothing touches the network.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from monitor.adapter import OrchestratorMonitor
from monitor.campsites import load_campsites
from monitor.clock import FakeClock
from monitor.inject import inject_cancellation
from monitor.monitor import Monitor
from monitor.recgov_parser import CampgroundMonth, SiteMonth
from monitor.repository import SnapshotRepository
from monitor.seen import MemorySeenStore
from monitor.snapshot import Snapshot
from monitor.source import ReplaySource
from notifier.sent_log import InMemorySentLog
from notifier.service import Notifier
from orchestrator import Orchestrator, TripStatus, make_stub_agents
from orchestrator.stubs import StubIntake
from schemas import Contact, Provenance

T0 = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)  # = orchestrator.fakes.NOW
DEC = date(2026, 12, 1)
UPPER_PINES = 232447
LINK = "https://www.recreation.gov/camping/campsites/88"


class FakeEmail:
    name = "email"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str | None]] = []

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        self.sent.append((to, text, subject))
        return f"mail-{len(self.sent)}"


class Directory:
    def __init__(self, *contacts: Contact) -> None:
        self.by_id = {c.contact_id: c for c in contacts}

    def lookup(self, ref: str) -> Contact | None:
        return self.by_id.get(ref)


def _taken_site() -> SiteMonth:
    """Site 88 on Dec 2 to 6, all reserved: nothing to alert about yet."""
    real = load_campsites()["88"]
    nights = {date(2026, 12, d): "reserved" for d in range(2, 7)}
    return SiteMonth(
        campsite_id="88",
        site=real.site_name,
        loop=real.loop,
        site_type=real.site_type,
        nights=nights,  # type: ignore[arg-type]
    )


def build(tmp_path):
    clock = FakeClock(T0)
    repo = SnapshotRepository(tmp_path)
    base = Snapshot(
        taken_at=T0 - timedelta(minutes=5),
        origin="real",
        source="saved answer",
        month=CampgroundMonth(UPPER_PINES, DEC, (_taken_site(),)),
    )
    repo.save(base)
    repo.save(
        inject_cancellation(
            base, "88", date(2026, 12, 3), date(2026, 12, 5), T0 + timedelta(minutes=5)
        )
    )
    # The real facts of site 88 from Hussain's data/clean/campsites.csv, so this test also runs the
    # real data path: a refresh that broke the Monitor's reading of a site would fail here.
    info = load_campsites()["88"]
    monitor = Monitor(ReplaySource(repo, clock), {"88": info}, MemorySeenStore())

    me = Contact(
        contact_id="user-1",
        user_id="user-1",
        role="self",
        name="Alex",
        email="alex@example.com",
        provenance=Provenance(source="test", fetched_at=T0),
    )
    email = FakeEmail()
    notifier = Notifier(Directory(me), {"email": email}, InMemorySentLog())
    agents = make_stub_agents(
        intake=StubIntake(contacts=[me]),
        monitor=OrchestratorMonitor(monitor),
        notifier=notifier,
    )
    orch = Orchestrator(agents, clock=clock.now)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hi")
    assert orch.get("t-1").status == TripStatus.WATCHING
    return clock, orch, email


def test_a_cancellation_in_replayed_answers_becomes_one_email(tmp_path) -> None:
    clock, orch, email = build(tmp_path)

    orch.poll_availability()  # the first look is only a baseline
    assert email.sent == [] and orch.get("t-1").status == TripStatus.WATCHING

    clock.advance(5 * 60)  # the replay clock reaches the cancellation
    orch.poll_availability()
    assert len(email.sent) == 1
    to, body, subject = email.sent[0]
    assert to == "alex@example.com"
    real = load_campsites()["88"]
    assert "Upper Pines" in body and "Dec 3" in body and body.endswith(LINK)
    assert f"site {real.site_name}" in body  # the real site name, not one made up here
    assert "Campsite open" in (subject or "")
    trip = orch.get("t-1")
    assert trip.status == TripStatus.AWAITING_BOOKING
    assert trip.opening is not None and trip.opening.campsite_id == "88"
    assert [e.type for e in orch.events].count("AlertSent") == 1

    clock.advance(5 * 60)  # nothing changed: the same opening must not alert again
    orch.poll_availability()
    assert len(email.sent) == 1
