"""Run the Monitor on a schedule, on a clock we control.

Polls at the start and then every `interval_seconds`. If a poll is slow, ticks it missed are
skipped instead of piling up. A source error is recorded and the schedule goes on; a block stops it
(the Orchestrator pauses the watches and tells the user). Any other error is a bug and is raised.
With `FakeClock` an hour of polling takes no time, which is how the speed test works.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from schemas import Opening

from .clock import Clock
from .errors import AvailabilityBlocked, SourceError


@dataclass
class ScheduleReport:
    polls: list[datetime] = field(default_factory=list)
    found: list[tuple[datetime, Opening]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    blocked: AvailabilityBlocked | None = None


def run_schedule(
    poll: Callable[[datetime], list[Opening]],
    clock: Clock,
    interval_seconds: float,
    until: datetime,
) -> ScheduleReport:
    """Poll from now until `until` (not included)."""
    if interval_seconds <= 0:
        raise ValueError("the interval must be more than 0 seconds")
    from datetime import timedelta

    step = timedelta(seconds=interval_seconds)
    report = ScheduleReport()
    tick = clock.now()
    while tick < until:
        wait = (tick - clock.now()).total_seconds()
        if wait > 0:
            clock.sleep(wait)
        now = clock.now()
        report.polls.append(now)
        try:
            openings = poll(now)
        except AvailabilityBlocked as err:
            report.blocked = err
            break
        except SourceError as err:
            report.errors.append(f"{now.isoformat()}: {type(err).__name__}: {err}")
        else:
            report.found += [(now, opening) for opening in openings]
        tick += step
        finished = clock.now()
        while tick <= finished:  # a slow poll skips the ticks it missed
            tick += step
    return report
