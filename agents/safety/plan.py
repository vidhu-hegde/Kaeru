"""Simple stand-ins for the shared formats, and a reader for the safety test trips.

The checker reads plans by field name, so the real schemas.HikePlan / schemas.Conditions
objects work too. These small classes let the checker and the test trips run before the
shared formats are merged (CLAUDE.md: use a stub or fake for other people's work).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .rules import Profile

# The Conditions values that carry a source and time (schemas/conditions.py VALUE_FIELDS).
VALUE_FIELDS = (
    "temp_high_f",
    "temp_low_f",
    "precip_chance_pct",
    "wind_mph",
    "nws_alerts",
    "sunrise",
    "sunset",
    "daylight_minutes",
)


@dataclass(frozen=True)
class Provenance:
    source: str
    fetched_at: datetime


@dataclass(frozen=True)
class Closure:
    kind: str
    name: str
    status: str
    trail_id: str | None = None
    starts_on: date | None = None
    ends_on: date | None = None


@dataclass(frozen=True)
class HourlyWeather:
    """Same fields as schemas.conditions.HourlyWeather."""

    time: datetime
    temp_f: float
    precip_chance_pct: int
    thunder_chance_pct: int
    wind_mph: float
    gust_mph: float | None = None  # optional in the shared format (schema 2.2.0)


@dataclass(frozen=True)
class Conditions:
    park_code: str
    date: date
    temp_high_f: float | None
    temp_low_f: float | None
    precip_chance_pct: int | None
    wind_mph: float | None
    sunrise: datetime
    sunset: datetime
    field_provenance: dict[str, Provenance]
    nws_alerts: tuple[str, ...] = ()
    closures: tuple[Closure, ...] = ()
    # Same as schemas.Conditions: False beyond the ~7-day forecast, and the 4 weather values
    # above are then None.
    forecast_available: bool = True
    # Same as schemas.Conditions.hourly (schema 2.1.0): one entry per hour, may be empty.
    hourly: tuple[HourlyWeather, ...] = ()


@dataclass(frozen=True)
class Hike:
    trail_id: str
    start_time: datetime
    expected_return: datetime
    est_duration_minutes: int


@dataclass(frozen=True)
class HikeDay:
    date: date
    hikes: tuple[Hike, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class TripCase:
    id: str
    expected_status: str
    expected_flags: tuple[str, ...]
    why: str
    profile: Profile
    checked_at: datetime
    days: tuple[HikeDay, ...]
    conditions: dict[date, Conditions]


def _opt_date(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def trip_from_json(t: dict[str, Any]) -> TripCase:
    """Turn one entry of eval/safety_trips/trips.json into checker inputs."""
    days: list[HikeDay] = []
    conditions: dict[date, Conditions] = {}
    for d in t["days"]:
        day = date.fromisoformat(d["date"])
        c = d["conditions"]
        prov = Provenance("safety test trip", datetime.fromisoformat(c["fetched_at"]))
        conditions[day] = Conditions(
            park_code=c["park_code"],
            date=day,
            temp_high_f=c["temp_high_f"],
            temp_low_f=c["temp_low_f"],
            precip_chance_pct=c["precip_chance_pct"],
            wind_mph=c["wind_mph"],
            sunrise=datetime.fromisoformat(c["sunrise"]),
            sunset=datetime.fromisoformat(c["sunset"]),
            field_provenance=dict.fromkeys(VALUE_FIELDS, prov),
            nws_alerts=tuple(c["nws_alerts"]),
            closures=tuple(
                Closure(
                    kind=cl["kind"],
                    name=cl["name"],
                    status=cl["status"],
                    trail_id=cl.get("trail_id"),
                    starts_on=_opt_date(cl.get("starts_on")),
                    ends_on=_opt_date(cl.get("ends_on")),
                )
                for cl in c["closures"]
            ),
            hourly=tuple(
                HourlyWeather(
                    time=datetime.fromisoformat(h["time"]),
                    temp_f=h["temp_f"],
                    precip_chance_pct=h["precip_chance_pct"],
                    thunder_chance_pct=h["thunder_chance_pct"],
                    wind_mph=h["wind_mph"],
                    gust_mph=h.get("gust_mph"),
                )
                for h in c.get("hourly", ())
            ),
        )
        days.append(
            HikeDay(
                date=day,
                hikes=tuple(
                    Hike(
                        trail_id=h["trail_id"],
                        start_time=datetime.fromisoformat(h["start_time"]),
                        expected_return=datetime.fromisoformat(h["expected_return"]),
                        est_duration_minutes=h["est_duration_minutes"],
                    )
                    for h in d["hikes"]
                ),
            )
        )
    return TripCase(
        id=t["id"],
        expected_status=t["expected_status"],
        expected_flags=tuple(t["expected_flags"]),
        why=t["why"],
        profile=Profile(**t["profile"]),
        checked_at=datetime.fromisoformat(t["check_time"]),
        days=tuple(days),
        conditions=conditions,
    )
