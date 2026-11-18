"""When a hike may start, and when its timer says the hiker is due back.

The late-hiker timer must run on when the hiker REALLY starts, not on the plan's times:

- A hike can only start on its own day (park time). Starting tomorrow's hike today would set
  "back by" to tomorrow, so a hiker lost today would not be missed until then. A hike whose day
  has passed has to be planned again.
- A late start moves "back by" by the same delay, so the hiker is not reported late while still
  walking at the planned pace (a false alarm that teaches people to ignore the real one).
- A late start that would bring the hiker back after sunset is refused: the plan was made to
  finish in daylight. They plan again for an earlier or shorter hike.
- An early start keeps the planned return time.

Numbers only from code (CLAUDE.md): everything here is date and time arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta


class StartRefused(ValueError):
    """The hike may not start now. The message is plain words, safe to show to the hiker."""


@dataclass(frozen=True)
class StartPlan:
    start_time: (
        datetime  # when the hiker really starts: the timer and the alert use this
    )
    expected_return_at: datetime  # planned return, moved by a late start's delay
    delay: timedelta  # 0 for an on-time or early start


def _clock(t: datetime) -> str:
    # Not strftime("%-I"): that flag does not exist on Windows.
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def plan_start(
    day: date,
    planned_start: datetime,
    planned_return: datetime,
    sunset: datetime | None,
    now: datetime,
) -> StartPlan:
    """The real start and return for a hike planned for `day`, tapped at `now`. Raises
    `StartRefused` when it may not start."""
    here = now.astimezone(planned_start.tzinfo)
    if here.date() < day:
        raise StartRefused(
            f"This hike is planned for {day:%A, %B} {day.day}. You can start it on that day."
        )
    if here.date() > day:
        raise StartRefused(
            f"This hike was planned for {day:%A, %B} {day.day}, which has passed. "
            "Plan again to get a hike for a day that is still ahead."
        )
    delay = max(timedelta(0), now - planned_start)
    expected = planned_return + delay
    if delay > timedelta(0) and sunset is not None and expected > sunset:
        raise StartRefused(
            f"Starting now, you would be back around {_clock(expected)}, after sunset "
            f"({_clock(sunset)}). Plan again for an earlier or shorter hike."
        )
    return StartPlan(start_time=now, expected_return_at=expected, delay=delay)
