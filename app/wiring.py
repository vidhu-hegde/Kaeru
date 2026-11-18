"""Builds the running app from the environment: which stores, which agents, which settings.

Environment (see `.env.example`):
- `DATABASE_URL`: set, and trips, profiles, accounts, sessions and paused plans live in Postgres
  and survive a restart. Not set, and everything is in memory (local demo, tests).
- `INTERNAL_API_KEY`: the key for `/api/v1/internal/*`. Not set, and those endpoints are off.
- `COOKIE_SECURE`: `true` (default). Set `false` only for plain-http local development.
- `SCHEDULER`: `on` (default) runs the check-in, availability and daily housekeeping ticks; `off` for tests.

Agents: Intake, Reviewer and Check-in are the real ones. The rest are still the stubs from
`orchestrator/stubs.py` until their owners land them, and `/health` says which, so nobody mistakes
the demo for a live system. The Check-in alerts go to the console, not to a phone, until the real
Notifier exists: `/health` reports `alerts_reach_people: false`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI

from orchestrator import Orchestrator, make_stub_agents
from orchestrator.scheduler import Scheduler

from .api import Settings, create_app
from .auth import Auth, AuthStore, MemoryAuthStore

log = logging.getLogger("trailmate.app")

REAL = ("intake", "reviewer", "checkin")


class ConsoleNotifier:
    """Stands in for the Notifier (Francesca) in the Check-in Monitor: logs, sends nothing."""

    def __init__(self) -> None:
        self.messages: list[Any] = []

    def send(self, message: Any) -> None:
        self.messages.append(message)  # the full text stays in memory, for tests
        # Never log the text: it holds the hiker's name, trail and times.
        log.warning(
            "ALERT NOT SENT (console only, no Notifier yet): kind=%s hike_ref=%s",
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

    def status(self) -> dict[str, Any]:
        return {
            "stub_agents": self.stubs,
            "alerts_reach_people": False,
            "storage": "postgres" if self.closers else "memory",
            "scheduler": self.scheduler is not None,
        }


def build_agents() -> tuple[Any, list[str]]:
    from agents.checkin import CheckInMonitor, MemoryStore
    from agents.intake import InMemoryStore, IntakeAgent
    from orchestrator.adapters import CheckInAdapter, ReviewerAdapter

    agents = make_stub_agents(
        intake=IntakeAgent(store=InMemoryStore()),
        reviewer=ReviewerAdapter(),
        checkin=CheckInAdapter(CheckInMonitor(ConsoleNotifier(), MemoryStore())),
    )
    stubs = [
        name for name in vars(agents) if name not in REAL and not name.startswith("_")
    ]
    return agents, stubs


def build_runtime(env: Mapping[str, str] | None = None) -> Runtime:
    env = os.environ if env is None else env
    agents, stubs = build_agents()
    closers: list[Callable[[], None]] = []
    auth_store: AuthStore = MemoryAuthStore()
    kwargs: dict[str, Any] = {}

    url = env.get("DATABASE_URL")
    if url:
        from orchestrator.checkpoint import postgres_saver
        from orchestrator.postgres import PostgresTripStore, PostgresUserStore, connect

        from .auth import PostgresAuthStore

        conn = connect(url)
        closers.append(conn.close)
        saver = postgres_saver(url)
        closers.append(saver.conn.close)
        kwargs = {
            "store": PostgresTripStore(conn),
            "users": PostgresUserStore(conn),
            "checkpointer": saver,
        }
        auth_store = PostgresAuthStore(conn)

    orch = Orchestrator(agents, **kwargs)
    settings = Settings(
        cookie_secure=env.get("COOKIE_SECURE", "true").lower() != "false",
        internal_key=env.get("INTERNAL_API_KEY") or None,
    )
    scheduler = Scheduler(orch) if env.get("SCHEDULER", "on").lower() != "off" else None
    return Runtime(orch, Auth(auth_store), settings, scheduler, stubs, closers)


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
