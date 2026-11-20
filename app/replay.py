"""The app's Availability Monitor: replay of saved answers, on a clock that moves one step per poll.

Recreation.gov may not be polled on a schedule (docs/decisions/006-availability-source.md), so the
deployed app replays saved answers (`data/snapshots`), the same way `python -m monitor --replay`
does. Real answers stay labelled real; an optional made-up cancellation is labelled synthetic.

The replay clock starts when the newest saved answer was taken and moves forward by one step
(`step_minutes`) after every poll. So the first poll only learns what is already free (the
baseline), and the cancellation, saved one step later, shows up on the second poll. Nothing is
written to the snapshot folder (the replay works on a private copy) and nothing touches the network.
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from schemas import Opening, Watch

log = logging.getLogger("trailmate.replay")

_EVERYTHING = (datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC))


class ReplayMonitor:
    """Fits the saved answers to the Orchestrator's `AvailabilityMonitor` port."""

    def __init__(
        self,
        folder: Path,
        *,
        step_minutes: float = 5.0,
        cancellation: tuple[str, date, date] | None = None,
    ) -> None:
        from monitor.adapter import OrchestratorMonitor
        from monitor.campsites import load_campsites
        from monitor.clock import FakeClock
        from monitor.inject import InjectionError, inject_cancellation
        from monitor.monitor import Monitor
        from monitor.repository import SnapshotRepository
        from monitor.seen import MemorySeenStore
        from monitor.source import ReplaySource

        if step_minutes <= 0:
            raise ValueError("the replay step must be more than 0 minutes")
        saved = list(SnapshotRepository(folder).iter_range(*_EVERYTHING))
        if not saved:
            raise ValueError(f"no saved availability answers in {folder}")
        self._scratch = tempfile.TemporaryDirectory(prefix="kaeru-replay-")
        replay = SnapshotRepository(Path(self._scratch.name))
        for snapshot in saved:
            replay.save(snapshot)  # a private copy: the saved folder is never written
        started = max(s.taken_at for s in saved)
        self._step = timedelta(minutes=step_minutes)
        self.cancellation_added = False
        if cancellation is not None:
            campsite_id, first, last = cancellation
            base = next(
                (
                    candidate
                    for s in saved
                    if (
                        candidate := replay.latest(
                            s.month.campground_id, first.replace(day=1)
                        )
                    )
                    and any(x.campsite_id == campsite_id for x in candidate.month.sites)
                ),
                None,
            )
            try:
                if base is None:
                    raise InjectionError(
                        f"campsite {campsite_id} has no saved answer for {first:%Y-%m}"
                    )
                replay.save(
                    inject_cancellation(
                        base, campsite_id, first, last, started + self._step
                    )
                )
                self.cancellation_added = True
            except InjectionError as err:
                # A wrong demo setting must not stop the app: replay without the cancellation.
                log.warning("no made-up cancellation added: %s", err)
        self.clock = FakeClock(started)
        self._monitor = OrchestratorMonitor(
            Monitor(
                ReplaySource(replay, self.clock), load_campsites(), MemorySeenStore()
            )
        )

    @property
    def warnings(self) -> list[str]:
        return self._monitor.warnings

    def poll(self, watches: Sequence[Watch], now: datetime) -> list[Opening]:
        try:
            return self._monitor.poll(watches, now)
        finally:
            self.clock.advance(
                self._step.total_seconds()
            )  # the next poll sees the next answer


def parse_cancellation(text: str) -> tuple[str, date, date] | None:
    """`MONITOR_DEMO_CANCELLATION="100 2026-11-20 2026-11-22"`: campsite, first night, departure
    day (the same three values as `python -m monitor --inject-cancellation`)."""
    parts = text.split()
    if not parts:
        return None
    try:
        campsite_id, first, last = parts
        return campsite_id, date.fromisoformat(first), date.fromisoformat(last)
    except ValueError:
        log.warning(
            "MONITOR_DEMO_CANCELLATION must be 'SITE FIRST_NIGHT DEPARTURE_DAY': ignored"
        )
        return None
