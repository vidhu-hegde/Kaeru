"""Fits the Monitor to the Orchestrator's `AvailabilityMonitor` port (orchestrator/agents.py).

The Orchestrator catches its own `AvailabilityBlocked` to pause the watches and tell the user.
Ours is a different class, so without this it would escape and crash the poll.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from orchestrator.agents import AvailabilityBlocked as OrchestratorBlocked
from schemas import Opening, Watch

from .errors import AvailabilityBlocked
from .monitor import Monitor


class OrchestratorMonitor:
    def __init__(self, monitor: Monitor) -> None:
        self._monitor = monitor

    @property
    def warnings(self) -> list[str]:
        return self._monitor.warnings

    def poll(self, watches: Sequence[Watch], now: datetime) -> list[Opening]:
        try:
            return self._monitor.poll(watches, now)
        except AvailabilityBlocked as err:
            raise OrchestratorBlocked(
                f"{err} (the source asked us to wait {err.retry_after_seconds} s)"
            ) from err
