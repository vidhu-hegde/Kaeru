"""Walking time from an elevation profile, with Tobler's hiking function.

    speed (km/h) = 6 * exp(-3.5 * |slope + 0.05|),   slope = rise / run

(Tobler, W. 1993, "Three presentations on geographical analysis and modeling", NCGIA TR 93-1.)
The fastest pace, 6 km/h, is on a gentle 5% downhill; flat ground is about 5.04 km/h; steep
climbs and steep descents are both slow. Each ~30 m step of the USGS profile gets its own speed.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

KMH_MAX = 6.0
SLOPE_DECAY = 3.5
SLOPE_OFFSET = 0.05
MAX_SLOPE = (
    1.0  # steeper than 45 degrees is a data glitch (cliff in the elevation model)
)


def speed_kmh(slope: float) -> float:
    """Tobler's walking speed for a slope (rise / run, e.g. 0.10 = 10% uphill)."""
    slope = max(-MAX_SLOPE, min(MAX_SLOPE, slope))
    return KMH_MAX * math.exp(-SLOPE_DECAY * abs(slope + SLOPE_OFFSET))


def minutes_for(points: Sequence[tuple[float, float]]) -> float:
    """Walking minutes along (distance_m, elevation_m) points, in the order given."""
    total = 0.0
    for (d0, e0), (d1, e1) in itertools.pairwise(points):
        run = d1 - d0
        if run <= 0:
            continue
        total += (run / 1000) / speed_kmh((e1 - e0) / run) * 60
    return total


def reversed_profile(
    points: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    """The same profile walked back the other way (for the return leg of out-and-back trails)."""
    end = points[-1][0]
    return [(end - d, e) for d, e in reversed(points)]


def uniform_profile(miles: float, climb_ft: float) -> list[tuple[float, float]]:
    """A straight, even-slope walk (used for access walks, where we only know miles and climb)."""
    return [(0.0, 0.0), (miles * 1609.344, climb_ft / 3.28084)]
