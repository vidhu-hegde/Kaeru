"""Weather for one park and day from the National Weather Service (NWS), hour by hour.

Port and adapters (CLAUDE.md): `WeatherSource` is the small interface; `NwsSource` calls
api.weather.gov, and `SavedSource` replays saved NWS answers (tests and demo). Live calls only
happen in `NwsSource`, and only in tests marked `live`.

From the NWS gridpoint forecast we take temperature, chance of rain, chance of thunder, wind and
gusts. NWS gives each value for a time range (e.g. "10% for 6 hours"); we split them into hours
in the park's time zone. An hour enters `hourly` only when all four required values exist (temp,
rain, thunder, wind); a missing value is never guessed as 0 or "calm". A gust is kept only when
NWS has one and it is at least the steady wind, otherwise `gust_mph` stays empty.
"""

from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from .sun import PARK_POINTS

NWS = "https://api.weather.gov"
USER_AGENT = (
    "trip-copilot-class-project"  # NWS asks for a User-Agent; no personal details
)
TIMEOUT_S = 30
KMH_PER_MPH = 1.609344


class WeatherUnavailable(Exception):
    """The weather source didn't answer. The caller must not plan as if the data were fresh."""


@dataclass(frozen=True)
class Hour:
    time: datetime  # start of the hour, park time zone
    temp_f: float | None
    precip_chance_pct: int | None
    thunder_chance_pct: int | None
    wind_mph: float | None
    gust_mph: float | None


@dataclass(frozen=True)
class Forecast:
    hours: dict[datetime, Hour]  # every forecast hour, keyed by its UTC start
    source: str
    fetched_at: datetime
    alerts: tuple[dict[str, Any], ...]  # NWS active alerts: event, onset, ends, expires


class WeatherSource(Protocol):
    def forecast(self, park_code: str, now: datetime) -> Forecast: ...


# ---------- turning NWS time ranges into hours ----------

_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?$")


def _hours_of(valid_time: str) -> list[datetime]:
    """'2026-11-17T13:00:00+00:00/PT6H' -> the 6 hour starts it covers (UTC)."""
    start_text, duration = valid_time.split("/")
    start = datetime.fromisoformat(start_text)
    m = _DURATION.match(duration)
    if not m:
        raise ValueError(f"unexpected NWS duration: {duration}")
    n = int(m.group(1) or 0) * 24 + int(m.group(2) or 0)
    return [start + timedelta(hours=i) for i in range(max(n, 1))]


def _series(grid: dict[str, Any], name: str) -> dict[datetime, float]:
    out: dict[datetime, float] = {}
    for v in (grid.get(name) or {}).get("values", []):
        if v.get("value") is None:
            continue
        for h in _hours_of(v["validTime"]):
            out[h] = float(v["value"])
    return out


def parse_gridpoint(grid: dict[str, Any], park_code: str) -> dict[datetime, Hour]:
    """NWS gridpoint properties -> one Hour per UTC hour start (units converted)."""
    tz = ZoneInfo(PARK_TIMEZONES[park_code])
    temp_c = _series(grid, "temperature")
    pop = _series(grid, "probabilityOfPrecipitation")
    thunder = _series(grid, "probabilityOfThunder")
    wind_kmh = _series(grid, "windSpeed")
    gust_kmh = _series(grid, "windGust")
    hours: dict[datetime, Hour] = {}
    for t in sorted(set(temp_c) | set(pop) | set(thunder) | set(wind_kmh)):
        wind = round(wind_kmh[t] / KMH_PER_MPH, 1) if t in wind_kmh else None
        gust = round(gust_kmh[t] / KMH_PER_MPH, 1) if t in gust_kmh else None
        if gust is not None and (wind is None or gust < wind):
            gust = (
                None  # a gust below the steady wind is a data mistake: leave it empty
            )
        hours[t] = Hour(
            time=t.astimezone(tz),
            temp_f=round(temp_c[t] * 9 / 5 + 32, 1) if t in temp_c else None,
            precip_chance_pct=round(pop[t]) if t in pop else None,
            thunder_chance_pct=round(thunder[t]) if t in thunder else None,
            wind_mph=wind,
            gust_mph=gust,
        )
    return hours


PARK_TIMEZONES = {"yose": "America/Los_Angeles", "acad": "America/New_York"}


def hours_on(forecast: Forecast, park_code: str, day: date) -> list[Hour]:
    """The forecast hours that start on `day` in the park's time zone, in order."""
    tz = ZoneInfo(PARK_TIMEZONES[park_code])
    return sorted(
        (h for h in forecast.hours.values() if h.time.astimezone(tz).date() == day),
        key=lambda h: h.time,
    )


def complete(h: Hour) -> bool:
    """All four values Safety needs are present (gust is optional)."""
    return None not in (h.temp_f, h.precip_chance_pct, h.thunder_chance_pct, h.wind_mph)


# ---------- adapters ----------


def _get(url: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/geo+json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return json.load(resp)
    except (OSError, http.client.HTTPException, ValueError) as e:
        # OSError covers URLError, timeouts and dropped connections; ValueError covers bad JSON
        raise WeatherUnavailable(f"NWS did not answer: {e}") from None


class NwsSource:
    """Live NWS (api.weather.gov). The gridpoint URL per park is looked up once and reused."""

    def __init__(self) -> None:
        self._grid_url: dict[str, str] = {}

    def forecast(self, park_code: str, now: datetime) -> Forecast:
        lat, lon = PARK_POINTS[park_code]
        if park_code not in self._grid_url:
            self._grid_url[park_code] = _get(f"{NWS}/points/{lat},{lon}")["properties"][
                "forecastGridData"
            ]
        url = self._grid_url[park_code]
        grid = _get(url)["properties"]
        alerts = _get(f"{NWS}/alerts/active?point={lat},{lon}").get("features", [])
        return Forecast(
            hours=parse_gridpoint(grid, park_code),
            source=f"nws gridpoint forecast {url}",
            fetched_at=now,
            alerts=tuple(f["properties"] for f in alerts),
        )


class SavedSource:
    """Replays a saved NWS answer (tests/hussain/fixtures/nws_<park>.json) without the network."""

    def __init__(self, folder: Path, fetched_at: datetime) -> None:
        self.folder = folder
        self.fetched_at = fetched_at

    def forecast(self, park_code: str, now: datetime) -> Forecast:
        saved = json.loads(
            (self.folder / f"nws_{park_code}.json").read_text(encoding="utf-8")
        )
        return Forecast(
            hours=parse_gridpoint(saved["gridpoint"], park_code),
            source=f"nws gridpoint forecast {saved['points']['forecastGridData']} (saved)",
            fetched_at=self.fetched_at,
            alerts=tuple(f["properties"] for f in saved["alerts"]["features"]),
        )
