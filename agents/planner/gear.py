"""The gear list for one day of hikes.

Code, not an LLM: the base is the National Park Service's "Ten Essentials"
(https://www.nps.gov/articles/10essentials.htm), plus items that the day's weather and trails
call for. No numbers are invented (no "carry 3 liters"); amounts are for the hiker to judge.

`HikePlan` has no field for gear yet, so the app gets it from `gear_for_day()`; a field in the
shared format is requested on the Planner PR.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Protocol

from agents.safety.trails import Trail

# NPS "Ten Essentials", in plain words.
TEN_ESSENTIALS: tuple[str, ...] = (
    "Map or offline trail map (phone signal can drop)",
    "Headlamp or flashlight, with spare batteries",
    "Sun protection: sunglasses, sunscreen, hat",
    "First aid kit",
    "Knife or multi-tool",
    "Fire starter (matches or lighter)",
    "Emergency shelter (space blanket)",
    "Extra food",
    "Extra water",
    "Extra layer of clothes",
)

COLD_F = 40  # a low under this calls for warm layers
HOT_F = 80  # a high at or over this calls for extra water and shade
RAIN_PCT = 30  # Safety's technical-trail limit; also the rain-gear line
LONG_DAY_MINUTES = 240  # four hours of hiking or more: bring a proper lunch


class ConditionsLike(Protocol):
    forecast_available: bool
    temp_high_f: float | None
    temp_low_f: float | None
    precip_chance_pct: int | None


class HikeLike(Protocol):
    trail_id: str
    est_duration_minutes: int


def gear_for_day(
    day: date,
    hikes: Sequence[HikeLike],
    conditions: ConditionsLike | None,
    trails: Mapping[str, Trail],
) -> tuple[str, ...]:
    """Everything to pack for this day's hikes: the Ten Essentials, then the extras."""
    extras: list[str] = []
    day_trails = [trails[h.trail_id] for h in hikes if h.trail_id in trails]

    if conditions is not None and conditions.forecast_available:
        if _at_least(conditions.precip_chance_pct, RAIN_PCT):
            extras.append("Rain jacket")
        if conditions.temp_low_f is not None and conditions.temp_low_f < COLD_F:
            extras.append("Warm hat, gloves and an insulated jacket")
        if _at_least(conditions.temp_high_f, HOT_F):
            extras.append("More water than usual, and plan breaks in the shade")
    else:
        extras.append("Rain jacket and a warm layer (no detailed forecast yet)")

    if any(day.month in t.icy_months for t in day_trails):
        extras.append("Shoes with good grip, and traction spikes for icy paths")
    if any(t.cliff_exposure for t in day_trails):
        extras.append("Stay on the trail near cliff edges; keep children close")
    if sum(h.est_duration_minutes for h in hikes) >= LONG_DAY_MINUTES:
        extras.append("Packed lunch")

    return TEN_ESSENTIALS + tuple(extras)


def _at_least(value: Any, limit: float) -> bool:
    return value is not None and value >= limit
