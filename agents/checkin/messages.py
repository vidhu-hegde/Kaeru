"""The words of check-in messages, from fixed templates.

The plan says the AI writes the late-hiker alert. That needs the shared LLM runner (llm/),
which doesn't exist yet, so these templates are used for now and stay as the fallback. Every
time and name in them comes from the hike record, never from an LLM.

The alert never says "call rescue for them"; it tells the contact what we know and leaves the
decision to them (CLAUDE.md: the app never contacts rescue services).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .monitor import HikeDetails


def clock(t: datetime) -> str:
    """'3:05 pm' in the hike's own time zone."""
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def day(t: datetime) -> str:
    return f"{t:%a} {t:%b} {t.day}"


def reminder(details: HikeDetails, alert_at: datetime) -> str:
    return (
        f"TrailMate: you planned to be back from {details.trail_name} by now. "
        f"Tap \"I'm back\" in the app. If we don't hear from you by {clock(alert_at)}, "
        f"we'll text your emergency contacts."
    )


def late_hiker(
    details: HikeDetails,
    contact_name: str,
    expected: datetime,
    off_route_since: datetime | None = None,
    off_route_until: datetime | None = None,
) -> str:
    off = ""
    if off_route_since is not None:
        left = clock(off_route_since.astimezone(expected.tzinfo))
        if off_route_until is None:
            off = f"Our route check has seen them off the trail since {left}. "
        else:
            back = clock(off_route_until.astimezone(expected.tzinfo))
            off = f"Our route check saw them off the trail from {left} to {back}. "
    return (
        f"TrailMate safety alert for {contact_name}: {details.hiker_name} has not checked in "
        f"after a hike. They planned to be back by {clock(expected)} on {day(expected)}. "
        f"Hike: {details.trail_name}, {details.park_name}. Started {clock(details.start_time)} "
        f"from {details.trailhead}. {off}Please try to call or text them. If you can't reach "
        f"them and are worried, call 911 and share these details. TrailMate has not "
        f"contacted anyone else."
    )


def all_clear(details: HikeDetails, contact_name: str, checked_in_at: datetime) -> str:
    return (
        f"TrailMate update for {contact_name}: good news, {details.hiker_name} checked in "
        f"at {clock(checked_in_at)} and is back from {details.trail_name}. No action needed."
    )


def off_route(details: HikeDetails, distance_m: float, away_since: datetime) -> str:
    return (
        f"TrailMate: you seem to be about {distance_m:.0f} m off {details.trail_name} "
        f"(since {clock(away_since)}). If you're not sure where you are, stop, check your map "
        f"and head back the way you came. Your planned return time hasn't changed."
    )
