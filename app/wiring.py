"""Builds the running app from the environment: which stores, which agents, which settings.

Environment (see `.env.example`):
- `DATABASE_URL`: set, and trips, profiles, accounts, sessions and paused plans live in Postgres
  and survive a restart. Not set, and everything is in memory (local demo, tests).
- `INTERNAL_API_KEY`: the key for `/api/v1/internal/*`. Not set, and those endpoints are off.
- `COOKIE_SECURE`: `true` (default). Set `false` only for plain-http local development.
- `SCHEDULER`: `on` (default) runs the check-in, availability and daily housekeeping ticks; `off` for tests.
- `MONITOR_REPLAY_DIR`: a folder of saved availability answers (`data/snapshots`). Set, and the
  Availability Monitor replays them on a clock that moves one step per poll (`app/replay.py`).
  Not set, and the Monitor is a stub. It never polls Recreation.gov (ADR 006).
  `MONITOR_REPLAY_STEP_MINUTES` (default 5) is the step; `MONITOR_DEMO_CANCELLATION="SITE FIRST_NIGHT
  DEPARTURE_DAY"` adds one made-up cancellation, labelled synthetic.

- `AGENTS`: `real` (default) plugs in the real agents that exist; `stub` keeps every agent a stub
  from `orchestrator/stubs.py` (for a quick look with no data files).
- `CONDITIONS_SOURCE`: `stub` (default) or `live`. Live asks the National Weather Service and the
  NPS alerts for the real forecast. A forecast only exists about 7 days ahead, so for a trip
  further away the Safety Checker flags "data may be out of date" instead of passing it.
- `TWILIO_*` and `SMTP_*` (see `.env.example`): with a text or email channel set up, the real
  Notifier sends campsite alerts and the late-hiker alerts. With none, alerts go to the console.
- `NOTIFIER_LOG_PATH`: the file where the Notifier remembers what it sent (never twice). Put it on
  a persistent disk, or a redeploy forgets it.

Agents. Real by default: Intake (Postgres when `DATABASE_URL` is set), Reader, Planner, Safety,
Reviewer and Check-in. Still stubs: the Availability Monitor (its saved answers need a replay clock),
Conditions (until `CONDITIONS_SOURCE=live`) and the Notifier (until a channel is set up). `/health`
and `/api/v1/status` say which, and `alerts_reach_people` is true only when a text or email channel is real,
so nobody mistakes a demo for a live system.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from orchestrator import Orchestrator, make_stub_agents
from orchestrator.scheduler import Scheduler
from orchestrator.stores import InMemoryUserStore, UserStore

from .api import Settings, create_app
from .auth import Auth, AuthStore, MemoryAuthStore

log = logging.getLogger("trailmate.app")


class ConsoleNotifier:
    """Used by the Check-in Monitor when no text or email channel is set up: logs, sends nothing."""

    def __init__(self) -> None:
        self.messages: list[Any] = []

    def send(self, message: Any) -> None:
        self.messages.append(message)  # the full text stays in memory, for tests
        # Never log the text: it holds the hiker's name, trail and times.
        log.warning(
            "ALERT NOT SENT (console only, no channel set up): kind=%s hike_ref=%s",
            getattr(message, "kind", "?"),
            getattr(message, "related_id", "?"),
        )


@dataclass
class Runtime:
    orch: Orchestrator
    auth: Auth
    settings: Settings
    scheduler: Scheduler | None
    stubs: list[str] = field(default_factory=list)
    closers: list[Callable[[], None]] = field(default_factory=list)
    channels: list[str] = field(
        default_factory=list
    )  # real alert channels: "sms", "email"
    availability: str = "stub"  # "replay" (saved answers) or "stub"

    def status(self) -> dict[str, Any]:
        return {
            "stub_agents": self.stubs,
            "alerts_reach_people": bool(self.channels),  # a text or an email channel
            "alert_channels": self.channels,
            "availability": self.availability,
            "storage": "postgres" if self.closers else "memory",
            "scheduler": self.scheduler is not None,
        }


@dataclass
class Built:
    agents: Any
    real: list[str]
    channels: list[str]
    availability: str = "stub"


def build_agents(
    env: Mapping[str, str] | None = None,
    users: UserStore | None = None,
    conn: Any = None,
) -> Built:
    """The agents the app runs with. `users` is the Orchestrator's own user store (the Notifier
    reads phone numbers from it at send time); `conn` is the Postgres connection, if any."""
    env = os.environ if env is None else env
    from agents.checkin import CheckInMonitor, MemoryStore
    from agents.intake import InMemoryStore, IntakeAgent
    from orchestrator.adapters import CheckInAdapter, ReviewerAdapter

    session_store: Any = InMemoryStore()
    if conn is not None:
        from agents.intake.postgres import PostgresSessionStore

        session_store = PostgresSessionStore(conn)
    checkin_store: Any = MemoryStore()
    if conn is not None:  # the late-hiker timer must survive a restart
        from orchestrator.postgres import PostgresCheckInStore

        checkin_store = PostgresCheckInStore(conn)
    parts: dict[str, Any] = {
        "intake": IntakeAgent(store=session_store),
        "reviewer": ReviewerAdapter(),
    }
    real = ["intake", "reviewer", "checkin"]

    if env.get("AGENTS", "real").lower() != "stub":
        from agents.planner import TripPlanner
        from agents.reader import ConfirmationReader
        from orchestrator.adapters import SafetyAdapter

        parts |= {
            "reader": ConfirmationReader(),
            "planner": TripPlanner(),
            "safety": SafetyAdapter(),
        }
        real += ["reader", "planner", "safety"]
        if env.get("CONDITIONS_SOURCE", "stub").lower() == "live":
            from agents.conditions import ConditionsAgent

            parts["conditions"] = ConditionsAgent()
            real.append("conditions")

    availability = "stub"
    replay_dir = env.get("MONITOR_REPLAY_DIR")
    if replay_dir:  # saved answers on a replay clock, never a live poll (ADR 006)
        from .replay import ReplayMonitor, parse_cancellation

        parts["monitor"] = ReplayMonitor(
            Path(replay_dir),
            step_minutes=float(env.get("MONITOR_REPLAY_STEP_MINUTES") or 5),
            cancellation=parse_cancellation(env.get("MONITOR_DEMO_CANCELLATION", "")),
        )
        real.append("monitor")  # the real Monitor code, on saved answers
        availability = "replay"

    notifier, channels = _notifier(env, users, conn)
    if notifier is not None:
        parts["notifier"] = notifier
        real.append("notifier")
    checkin_notifier: Any = notifier if notifier is not None else ConsoleNotifier()
    parts["checkin"] = CheckInAdapter(CheckInMonitor(checkin_notifier, checkin_store))
    return Built(make_stub_agents(**parts), real, channels, availability)


def _notifier(
    env: Mapping[str, str], users: UserStore | None, conn: Any = None
) -> tuple[Any, list[str]]:
    """The real Notifier when at least one channel is set up, else (None, [])."""
    from notifier.channels import SmtpEmailChannel, TwilioSmsChannel
    from notifier.errors import ChannelError

    if users is None:
        return None, []
    channels: dict[str, Any] = {}
    for name, make in (
        ("sms", TwilioSmsChannel.from_env),
        ("email", SmtpEmailChannel.from_env),
    ):
        try:
            channels[name] = make(env)
        except ChannelError:
            continue  # not set up: that channel is simply not used
    if not channels:
        return None, []
    from notifier.service import Notifier
    from orchestrator.directory import UserStoreDirectory

    log: Any
    if (
        conn is not None
    ):  # "never alert twice" must survive a redeploy (no disk on the free plan)
        from notifier.sent_log import PostgresSentLog

        log = PostgresSentLog(conn)
    else:
        from notifier.sent_log import SqliteSentLog

        path = Path(env.get("NOTIFIER_LOG_PATH") or "data/notifier_sent.db")
        path.parent.mkdir(parents=True, exist_ok=True)
        log = SqliteSentLog(path)
    return Notifier(UserStoreDirectory(users), channels, log), list(channels)


def build_runtime(env: Mapping[str, str] | None = None) -> Runtime:
    env = os.environ if env is None else env
    closers: list[Callable[[], None]] = []
    auth_store: AuthStore = MemoryAuthStore()
    kwargs: dict[str, Any] = {}
    users: UserStore = InMemoryUserStore()
    conn: Any = None

    url = env.get("DATABASE_URL")
    if url:
        from orchestrator.checkpoint import postgres_saver
        from orchestrator.postgres import PostgresTripStore, PostgresUserStore, connect

        from .auth import PostgresAuthStore

        conn = connect(url)
        closers.append(conn.close)
        saver = postgres_saver(url)
        closers.append(saver.conn.close)
        users = PostgresUserStore(conn)
        kwargs = {
            "store": PostgresTripStore(conn),
            "checkpointer": saver,
        }
        auth_store = PostgresAuthStore(conn)

    built = build_agents(env, users, conn)
    stubs = [
        name
        for name in vars(built.agents)
        if name not in built.real and not name.startswith("_")
    ]
    # Email is the only real channel: a contact with no email cannot be reached, so Start warns
    # about it and refuses when no contact has one. With a text channel too, or none (alerts go
    # to the log), Start does not check.
    email_only = built.channels == ["email"]
    orch = Orchestrator(
        built.agents, users=users, require_contact_email=email_only, **kwargs
    )
    settings = Settings(
        cookie_secure=env.get("COOKIE_SECURE", "true").lower() != "false",
        internal_key=env.get("INTERNAL_API_KEY") or None,
    )
    scheduler = Scheduler(orch) if env.get("SCHEDULER", "on").lower() != "off" else None
    return Runtime(
        orch,
        Auth(auth_store),
        settings,
        scheduler,
        stubs,
        closers,
        built.channels,
        built.availability,
    )


def create_app_from_env(
    env: Mapping[str, str] | None = None,
    health: Callable[[], dict[str, Any]] | None = None,
) -> FastAPI:
    runtime = build_runtime(env)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if runtime.scheduler:
            runtime.scheduler.start()
        try:
            yield
        finally:
            if runtime.scheduler:
                await runtime.scheduler.stop()
            for close in runtime.closers:
                close()

    app = create_app(
        runtime.orch,
        runtime.auth,
        runtime.settings,
        lifespan=lifespan,
        health=health,
        status=runtime.status,
    )
    app.state.runtime = runtime
    return app
