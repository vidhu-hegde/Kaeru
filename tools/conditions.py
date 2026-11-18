"""Tools 5 and 6 (TOOLS.md): `get_conditions` and `weather_window_score`. Every number from code.

`build_conditions` puts together one shared `Conditions` (schemas/conditions.py):
- weather: NWS hourly values (tools/weather.py). `forecast_available` is True only when EVERY
  hour still ahead on that day (from the current hour, or midnight for a later day) has all four
  values. Otherwise the four weather values are None and `hourly` is empty: no forecast is
  ever invented or filled in from a part of the day.
  Day values come from those hours: high/low = max/min temperature, `precip_chance_pct` and
  `wind_mph` = the highest hourly value.
- NWS alerts: the event names (e.g. "Winter Storm Warning") of active alerts that overlap the day.
- sun: tools/sun.py (NOAA method), always present.
- closures: tools/closures.py.

`weather_window_score` is comfort only, for the Planner's ranking (Supriya, T4). Safety never
reads it. The formula is written in TOOLS.md.
"""

from __future__ import annotations

import math
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from schemas.base import Provenance
from schemas.conditions import Conditions, HourlyWeather

from . import closures as closures_mod
from . import sun
from .closures import AlertSource, NpsAlertsApi
from .models import PARK_TIMEZONES, WeatherWindow
from .trail_data import ToolError, require_aware
from .weather import Forecast, Hour, NwsSource, WeatherSource, complete, hours_on

SOURCE_SUN = "mcp:get_conditions (sun: NOAA solar position)"
SOURCE_SCORE = "mcp:weather_window_score (nws hourly)"


def _check_park(park_code: str) -> None:
    if park_code not in PARK_TIMEZONES:
        raise ToolError(f"unknown park_code: {park_code} (use 'yose' or 'acad')")


def _hours_ahead(
    forecast: Forecast, park_code: str, day: date, now: datetime
) -> list[Hour]:
    """Forecast hours of `day` that have not ended yet at `now` (the current hour counts)."""
    current_hour = now.replace(minute=0, second=0, microsecond=0)
    return [h for h in hours_on(forecast, park_code, day) if h.time >= current_hour]


def _expected_hours(park_code: str, day: date, now: datetime) -> int:
    """How many hours of `day` are still ahead at `now` (23 or 25 on clock-change days)."""
    tz = PARK_TIMEZONES[park_code]
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    end = start + timedelta(days=1)
    start_utc, end_utc = start.astimezone(UTC), end.replace(tzinfo=tz).astimezone(UTC)
    first = max(
        start_utc, now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    )
    return max(0, math.ceil((end_utc - first).total_seconds() / 3600))


def usable_hours(
    forecast: Forecast, park_code: str, day: date, now: datetime
) -> list[Hour]:
    """The hours to plan with, or [] when the forecast doesn't fully cover what's left of `day`."""
    ahead = _hours_ahead(forecast, park_code, day, now)
    needed = _expected_hours(park_code, day, now)
    if needed == 0 or len(ahead) != needed or not all(complete(h) for h in ahead):
        return []
    return ahead


def _alert_events(forecast: Forecast, park_code: str, day: date) -> tuple[str, ...]:
    """NWS alert event names whose time span overlaps the day (no end time = still active)."""
    tz = PARK_TIMEZONES[park_code]
    day_start = datetime(day.year, day.month, day.day, tzinfo=tz)
    day_end = day_start + timedelta(days=1)
    events: list[str] = []
    for a in forecast.alerts:
        start_text = a.get("onset") or a.get("effective")
        end_text = a.get("ends") or a.get("expires")
        start = datetime.fromisoformat(start_text) if start_text else None
        end = datetime.fromisoformat(end_text) if end_text else None
        if (start is None or start < day_end) and (end is None or end > day_start):
            event = (a.get("event") or "").strip()
            if event and event not in events:
                events.append(event)
    return tuple(events)


def build_conditions(
    park_code: str,
    day: date,
    now: datetime,
    weather: WeatherSource,
    alerts: AlertSource,
) -> Conditions:
    """One Conditions for a park and local date. Raises WeatherUnavailable / AlertsUnavailable."""
    _check_park(park_code)
    require_aware(now, "now")
    forecast = weather.forecast(park_code, now)
    nps = alerts.alerts(park_code, now)

    nws_prov = Provenance(
        source=f"mcp:get_conditions ({forecast.source})", fetched_at=forecast.fetched_at
    )
    sun_prov = Provenance(source=SOURCE_SUN, fetched_at=now)
    sunrise, sunset = sun.sunrise_sunset(park_code, day, PARK_TIMEZONES[park_code])

    field_provenance = {
        "nws_alerts": nws_prov,
        "sunrise": sun_prov,
        "sunset": sun_prov,
        "daylight_minutes": sun_prov,
    }
    weather_values: dict[str, Any] = {}
    hourly: tuple[HourlyWeather, ...] = ()
    hours = usable_hours(forecast, park_code, day, now)
    if hours:
        weather_values = {
            "temp_high_f": max(h.temp_f for h in hours),  # type: ignore[type-var]
            "temp_low_f": min(h.temp_f for h in hours),  # type: ignore[type-var]
            "precip_chance_pct": max(h.precip_chance_pct for h in hours),  # type: ignore[type-var]
            "wind_mph": max(h.wind_mph for h in hours),  # type: ignore[type-var]
        }
        hourly = tuple(
            HourlyWeather(
                time=h.time,
                temp_f=h.temp_f,  # type: ignore[arg-type]
                precip_chance_pct=h.precip_chance_pct,  # type: ignore[arg-type]
                thunder_chance_pct=h.thunder_chance_pct,  # type: ignore[arg-type]
                wind_mph=h.wind_mph,  # type: ignore[arg-type]
                gust_mph=h.gust_mph,
            )
            for h in hours
        )
        field_provenance |= {name: nws_prov for name in weather_values} | {
            "hourly": nws_prov
        }

    closures = (
        closures_mod.campground_closures(park_code, day)
        + closures_mod.seasonal_trail_closures(park_code, day)
        + closures_mod.alert_closures(park_code, nps)
    )
    return Conditions(
        park_code=park_code,  # type: ignore[arg-type]
        date=day,
        forecast_available=bool(hours),
        **weather_values,
        nws_alerts=_alert_events(forecast, park_code, day),
        sunrise=sunrise,
        sunset=sunset,
        daylight_minutes=int((sunset - sunrise).total_seconds() // 60),
        field_provenance=field_provenance,
        closures=tuple(closures),
        hourly=hourly,
        provenance=Provenance(source="mcp:get_conditions", fetched_at=now),
    )


# ---------- tool 6: weather_window_score (comfort only) ----------

# Comfort penalties. These rank start times for the Planner; they are NOT safety limits.
RAIN_POINTS_PER_PCT = 0.4  # 50% rain chance -> -20
THUNDER_POINTS_PER_PCT = 0.8  # 30% thunder chance -> -24
HOT_ABOVE_F, HOT_POINTS_PER_F = 80.0, 2.0  # 90°F -> -20
COLD_BELOW_F, COLD_POINTS_PER_F = 35.0, 1.5  # 25°F -> -15
WINDY_ABOVE_MPH, WIND_POINTS_PER_MPH = 15.0, 2.0  # 25 mph -> -20
GUSTY_ABOVE_MPH, GUST_POINTS_PER_MPH = 25.0, 1.0  # 40 mph gust -> -15


def _hour_penalties(h: Hour) -> dict[str, tuple[float, str]]:
    """Comfort penalties for one complete hour: kind -> (points, reason text)."""
    t = h.time.strftime("%H:%M")
    p: dict[str, tuple[float, str]] = {}
    if h.thunder_chance_pct:
        p["thunder"] = (
            h.thunder_chance_pct * THUNDER_POINTS_PER_PCT,
            f"{h.thunder_chance_pct}% chance of thunderstorms at {t}",
        )
    if h.precip_chance_pct:
        p["rain"] = (
            h.precip_chance_pct * RAIN_POINTS_PER_PCT,
            f"{h.precip_chance_pct}% chance of rain at {t}",
        )
    if h.temp_f is not None and h.temp_f > HOT_ABOVE_F:
        p["hot"] = (
            (h.temp_f - HOT_ABOVE_F) * HOT_POINTS_PER_F,
            f"Hot: {h.temp_f:.0f}°F at {t}",
        )
    if h.temp_f is not None and h.temp_f < COLD_BELOW_F:
        p["cold"] = (
            (COLD_BELOW_F - h.temp_f) * COLD_POINTS_PER_F,
            f"Cold: {h.temp_f:.0f}°F at {t}",
        )
    if h.wind_mph is not None and h.wind_mph > WINDY_ABOVE_MPH:
        p["wind"] = (
            (h.wind_mph - WINDY_ABOVE_MPH) * WIND_POINTS_PER_MPH,
            f"Wind {h.wind_mph:.0f} mph at {t}",
        )
    if h.gust_mph is not None and h.gust_mph > GUSTY_ABOVE_MPH:
        p["gusts"] = (
            (h.gust_mph - GUSTY_ABOVE_MPH) * GUST_POINTS_PER_MPH,
            f"Gusts {h.gust_mph:.0f} mph at {t}",
        )
    return p


def window_score(
    forecast: Forecast,
    park_code: str,
    day: date,
    start_time: datetime,
    end_time: datetime,
) -> WeatherWindow:
    """Score 0-100 for the hours from start_time to end_time. None when any hour has no forecast.

    For each kind of discomfort (rain, thunder, heat, cold, wind, gusts) only the WORST hour in the
    window counts, so a long hike isn't punished just for being long. Score = 100 minus those
    worst penalties, never below 0. `worst_hour` is the hour with the biggest total penalty.
    """
    require_aware(start_time, "start_time")
    require_aware(end_time, "end_time")
    if end_time <= start_time:
        raise ToolError("end_time must be after start_time")
    tz = PARK_TIMEZONES[park_code]
    start, end = start_time.astimezone(tz), end_time.astimezone(tz)
    if start.date() != day:
        raise ToolError(
            f"start_time is not on {day.isoformat()} in the park's time zone"
        )
    prov = Provenance(source=SOURCE_SCORE, fetched_at=forecast.fetched_at)

    first = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    wanted = []
    t = first
    while t < end.astimezone(UTC):
        wanted.append(t)
        t += timedelta(hours=1)
    hours = [forecast.hours.get(w) for w in wanted]
    if any(h is None or not complete(h) for h in hours):
        return WeatherWindow(
            score=None, reasons=("no forecast yet",), worst_hour=None, provenance=prov
        )

    worst_by_kind: dict[str, tuple[float, str]] = {}
    total_by_hour: dict[datetime, float] = {}
    for h in hours:
        assert h is not None
        pen = _hour_penalties(h)
        total_by_hour[h.time] = sum(points for points, _ in pen.values())
        for kind, (points, reason) in pen.items():
            if points < 1:  # e.g. 1% rain: not worth a reason
                continue
            if kind not in worst_by_kind or points > worst_by_kind[kind][0]:
                worst_by_kind[kind] = (points, reason)
    penalty = sum(points for points, _ in worst_by_kind.values())
    reasons = tuple(
        reason for _, reason in sorted(worst_by_kind.values(), key=lambda pr: -pr[0])
    )
    worst = max(total_by_hour, key=lambda k: total_by_hour[k])
    return WeatherWindow(
        score=max(0, round(100 - penalty)),
        reasons=reasons,
        worst_hour=worst if total_by_hour[worst] > 0 else None,
        provenance=prov,
    )


# ---------- the MCP tool functions (live sources, short cache) ----------

CACHE_SECONDS = (
    15 * 60
)  # NWS updates about hourly; don't call it again for every tool call
_weather: WeatherSource = NwsSource()
_alerts: AlertSource = NpsAlertsApi()
_cache: dict[str, tuple[float, Forecast]] = {}


def use_sources(weather: WeatherSource, alerts: AlertSource) -> None:
    """Swap the live sources for fakes (tests, demo). Clears the cache."""
    global _weather, _alerts
    _weather, _alerts = weather, alerts
    _cache.clear()


class _CachedWeather:
    def forecast(self, park_code: str, now: datetime) -> Forecast:
        hit = _cache.get(park_code)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        fc = _weather.forecast(park_code, now)
        _cache[park_code] = (time.monotonic(), fc)
        return fc


def get_conditions(park_code: str, date: date) -> Conditions:
    return build_conditions(
        park_code, date, datetime.now(UTC), _CachedWeather(), _alerts
    )


def weather_window_score(
    park_code: str, date: date, start_time: datetime, end_time: datetime
) -> WeatherWindow:
    _check_park(park_code)
    forecast = _CachedWeather().forecast(park_code, datetime.now(UTC))
    return window_score(forecast, park_code, date, start_time, end_time)
