"""The scheduler: calls the two ticks on a timer (docs/api.md, "Endpoints for the backend only").

- `tick_checkins` every minute: the Check-in timer. Overdue hikes alert their contacts.
- `poll_availability` every few minutes: the Availability Monitor looks for new openings.

The late-hiker alert never waits for anything else: the two ticks run as separate loops, so a slow
or failing availability poll can never delay a check-in tick, and quiet hours are not looked at
here at all (they apply to campsite alerts only, in the Notifier).

A tick that raises is logged and the loop carries on. A crash must never stop the timer.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from .service import Orchestrator

log = logging.getLogger("trailmate.scheduler")

CHECKIN_EVERY_S = 60.0
AVAILABILITY_EVERY_S = 300.0


class Scheduler:
    def __init__(
        self,
        orch: Orchestrator,
        *,
        checkins_every: float = CHECKIN_EVERY_S,
        availability_every: float = AVAILABILITY_EVERY_S,
    ) -> None:
        self.orch = orch
        self.checkins_every = checkins_every
        self.availability_every = availability_every
        self.runs: dict[str, int] = {"checkins": 0, "availability": 0}
        self.failures: dict[str, int] = {"checkins": 0, "availability": 0}
        self._tasks: list[asyncio.Task[None]] = []

    def run_once(self, name: str) -> None:
        """One tick, never raising. Public so tests (and a manual run) can drive it."""
        tick: Callable[[], Any] = {
            "checkins": self.orch.tick_checkins,
            "availability": self.orch.poll_availability,
        }[name]
        self.runs[name] += 1
        try:
            tick()
        except Exception:
            self.failures[name] += 1
            log.exception("scheduler: %s tick failed", name)

    async def _loop(self, name: str, every: float) -> None:
        while True:
            await asyncio.to_thread(self.run_once, name)
            await asyncio.sleep(every)

    def start(self) -> None:
        if self._tasks:
            return
        self._tasks = [
            asyncio.create_task(self._loop("checkins", self.checkins_every)),
            asyncio.create_task(self._loop("availability", self.availability_every)),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
