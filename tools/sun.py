"""Sunrise and sunset by calculation (NOAA solar position method; no web call).

Equations from the NOAA Global Monitoring Laboratory solar calculator
(https://gml.noaa.gov/grad/solcalc/calcdetails.html). Sunrise and sunset are when the sun's
centre is 0.833 degrees below a flat horizon (refraction plus the sun's radius), the same
definition the US Naval Observatory uses. Mountains and cliffs are NOT included: in Yosemite
Valley the sun drops behind the walls earlier than the astronomical sunset.

Checked against the US Naval Observatory for both parks on 5 dates (within 2 minutes), see
tests/hussain/fixtures/usno_sun_times.json.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

# One reference point per park (Yosemite Valley; central Mount Desert Island).
PARK_POINTS: dict[str, tuple[float, float]] = {
    "yose": (37.7456, -119.5936),
    "acad": (44.34, -68.27),
}
ZENITH_DEG = 90.833


def _solar(t: float) -> tuple[float, float]:
    """Declination (radians) and equation of time (minutes) at Julian century t."""
    l0 = math.radians((280.46646 + t * (36000.76983 + t * 0.0003032)) % 360)
    m = math.radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    c = (
        math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2 * m) * (0.019993 - 0.000101 * t)
        + math.sin(3 * m) * 0.000289
    )
    omega = math.radians(125.04 - 1934.136 * t)
    app_long = math.radians(math.degrees(l0) + c - 0.00569 - 0.00478 * math.sin(omega))
    eps0 = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
    eps = math.radians(eps0 + 0.00256 * math.cos(omega))
    decl = math.asin(math.sin(eps) * math.sin(app_long))
    y = math.tan(eps / 2) ** 2
    eq_time = 4 * math.degrees(
        y * math.sin(2 * l0)
        - 2 * e * math.sin(m)
        + 4 * e * y * math.sin(m) * math.cos(2 * l0)
        - 0.5 * y * y * math.sin(4 * l0)
        - 1.25 * e * e * math.sin(2 * m)
    )
    return decl, eq_time


def _event_utc(day: date, lat: float, lon: float, rising: bool) -> datetime:
    """Sunrise or sunset in UTC, refined twice at the event time for accuracy."""
    jd0 = day.toordinal() + 1721424.5  # Julian day at 0h UTC
    minutes = 720.0  # first guess: noon UTC
    for _ in range(3):
        t = (jd0 + minutes / 1440 - 2451545.0) / 36525
        decl, eq_time = _solar(t)
        phi = math.radians(lat)
        cos_ha = math.cos(math.radians(ZENITH_DEG)) / (
            math.cos(phi) * math.cos(decl)
        ) - math.tan(phi) * math.tan(decl)
        ha = math.degrees(math.acos(max(-1.0, min(1.0, cos_ha))))
        minutes = 720 - 4 * (lon + (ha if rising else -ha)) - eq_time
    return datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(
        minutes=minutes
    )


def sunrise_sunset(park_code: str, day: date, tz) -> tuple[datetime, datetime]:
    """Sunrise and sunset for a park on a local date, in the park's time zone, to the minute."""
    lat, lon = PARK_POINTS[park_code]
    out = []
    for rising in (True, False):
        local = _event_utc(day, lat, lon, rising).astimezone(tz)
        # The UTC day can differ from the local day; recompute from the right UTC date.
        if local.date() != day:
            shift = 1 if local.date() < day else -1
            local = _event_utc(
                day + timedelta(days=shift), lat, lon, rising
            ).astimezone(tz)
        out.append((local + timedelta(seconds=30)).replace(second=0, microsecond=0))
    return out[0], out[1]
