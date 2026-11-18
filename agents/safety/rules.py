"""The safety rules from agents/safety/RULES.md, as code. Code decides; no LLM here.

Every rule returns a RuleResult: pass or flag, plus the numbers it used (`values`), so the
explanation and the Reviewer can cite them. Thresholds are the constants below, each named
after the rule that uses it; change them only together with RULES.md and the test trips.

Inputs are read by attribute name, using the field names of the shared formats (`Hike`,
`Conditions`, `Closure` in schemas/). So the real Pydantic objects and the simple test
objects in `agents.safety.plan` both work.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal, Protocol

from agents.checkin.monitor import grace_for
from tools.closures import access_road
from tools.tides import crossing_windows, fits_a_window, window_hours
from tools.trail_data import ToolError

from .trails import Trail, difficulty_score

# ---- Thresholds (RULES.md) -------------------------------------------------------------
DAYLIGHT_BUFFER_MIN = 60
STORM_PRECIP_PCT = 40
THUNDER_PCT = 30  # any hour of the hike, any trail (needs hourly data, D2)
STORM_ALERTS = (
    "Severe Thunderstorm Warning",
    "Severe Thunderstorm Watch",
    "Tornado Warning",
    "Tornado Watch",
    "Flash Flood Warning",
    "Flash Flood Watch",
    "Winter Storm Warning",
    "Blizzard Warning",
    "High Wind Warning",
    "Coastal Flood Warning",
)
TECHNICAL_WET_PCT = 30
HEAT_LONG_HIKE_F = 90
HEAT_LONG_HIKE_MIN = 120
HEAT_ANY_HIKE_F = 103
WIND_MPH = 30
WIND_GUST_MPH = 40  # gusts, when the hourly data has them (team choice, Nov 13)
ALTITUDE_FT = 8000
DATA_MAX_AGE = timedelta(hours=6)
FORECAST_DAYS = 7

# Flags the Planner cannot fix by changing hikes (Orchestrator review on #9). The Orchestrator
# sends these straight to the user ("data may be out of date") instead of using review rounds.
NOT_FIXABLE = frozenset({"data_fresh"})

# A passing rule can carry a warning for the user in its values (no schema change needed).
# Icy trail without a cliff edge: the hike is allowed, with a note about footing and gear.
ICY_WARNING = "icy_footing"
# Thunder soon after the planned return, within the Check-in grace period (Hussain, #36).
STORM_AFTER_WARNING = "storm_after_return"
# An NPS alert about the road to the trailhead that names no trail (e.g. a partial Park Loop
# Road closure): the hike passes, with the alert text beside it (D3, agreed on #57).
ROAD_ALERT_WARNING = "road_alert"
ALERT_TEXT_MAX = 200  # NPS alert text is data shown to the hiker; keep it short
# Web addresses, emails and phone numbers are taken out of quoted alert text: an alert (or
# something pretending to be one) must not hand the hiker a link or a number to call
# (Vidhu, #71). Links are built by code only (CLAUDE.md).
_ALERT_LINK = re.compile(
    r"https?://\S+|www\.\S+|\b[\w.-]+\.(?:gov|com|org|net|us|io)\b\S*|\S+@\S+",
    re.IGNORECASE,
)
_ALERT_PHONE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")


def quoted_alert(text: str) -> str:
    """Alert text safe to quote to the hiker: no links or phone numbers, one line, short."""
    text = _ALERT_PHONE.sub("[number removed]", _ALERT_LINK.sub("[link removed]", text))
    return " ".join(text.split())[:ALERT_TEXT_MAX]


# Fitness ladder (NPS Shenandoah difficulty score). Index 4 = no limit, very_good only.
LADDER = (50.0, 100.0, 150.0, 200.0, math.inf)
START_STEP = {"beginner": 0, "moderate": 1, "good": 2, "very_good": 4}
TOP_STEP_OTHERS = 3  # nobody but very_good reaches "no limit"

Experience = Literal["rarely", "few_per_year", "monthly", "weekly"]
FitnessLevel = Literal["beginner", "moderate", "good", "very_good"]
Value = float | int | str


# ---- Inputs ----------------------------------------------------------------------------
class HikeLike(Protocol):
    trail_id: str
    start_time: datetime
    expected_return: datetime
    est_duration_minutes: int


class ClosureLike(Protocol):
    kind: str
    name: str
    status: str
    trail_id: str | None
    starts_on: date | None
    ends_on: date | None


class ProvenanceLike(Protocol):
    fetched_at: datetime


class HourlyLike(Protocol):
    """One hour of forecast (schemas.conditions.HourlyWeather)."""

    time: datetime  # start of the hour
    temp_f: float
    precip_chance_pct: int
    thunder_chance_pct: int
    wind_mph: float
    # gust_mph: float | None  -- in schema 2.2.0; read with getattr so older data still works


class ConditionsLike(Protocol):
    # Beyond the ~7-day NWS forecast, forecast_available is False and these four are None.
    forecast_available: bool
    temp_high_f: float | None
    precip_chance_pct: int | None
    wind_mph: float | None
    nws_alerts: Sequence[str]
    sunrise: datetime
    sunset: datetime
    closures: Sequence[ClosureLike]
    field_provenance: dict[str, ProvenanceLike]


@dataclass(frozen=True)
class Profile:
    """What Safety needs from the user's profile (Intake Q12-Q15). See RULES.md request D4."""

    fitness_level: FitnessLevel
    experience: Experience
    recent_longest_miles: float | None = None
    recent_climb_ft: float | None = None

    @property
    def rarely_hikes(self) -> bool:
        return self.experience == "rarely"


@dataclass(frozen=True)
class RuleResult:
    """Same shape as schemas.safety_result.RuleResult."""

    rule_id: str
    passed: bool
    values: dict[str, Value] = field(default_factory=dict)


# ---- Fitness bands ---------------------------------------------------------------------
def hike_step(profile: Profile) -> int:
    """Which ladder step limits a single hike (RULES.md `fitness_per_hike`, steps 1-3)."""
    step = START_STEP[profile.fitness_level]
    if profile.rarely_hikes:
        step = max(0, step - 1)
    if (
        profile.recent_longest_miles
        and profile.recent_climb_ft
        and step < len(LADDER) - 1
    ):
        recent = difficulty_score(profile.recent_longest_miles, profile.recent_climb_ft)
        if recent > LADDER[step]:
            step = min(TOP_STEP_OTHERS, step + 1)
    return step


def day_step(profile: Profile) -> int:
    """A day may be one step harder than a single hike; 200 stays 200 (RULES.md)."""
    step = hike_step(profile)
    return step if step == len(LADDER) - 1 else min(TOP_STEP_OTHERS, step + 1)


def _limit(step: int) -> Value:
    return "none" if math.isinf(LADDER[step]) else LADDER[step]


# ---- Rules: one hike -------------------------------------------------------------------
def daylight_buffer(hike: HikeLike, c: ConditionsLike) -> RuleResult:
    before_sunset = (c.sunset - hike.expected_return).total_seconds() / 60
    after_sunrise = (hike.start_time - c.sunrise).total_seconds() / 60
    return RuleResult(
        "daylight_buffer",
        before_sunset >= DAYLIGHT_BUFFER_MIN and after_sunrise >= 0,
        {
            "return_minutes_before_sunset": round(before_sunset),
            "start_minutes_after_sunrise": round(after_sunrise),
            "buffer_required_min": DAYLIGHT_BUFFER_MIN,
        },
    )


def matched_storm_alert(c: ConditionsLike) -> str:
    """The first storm alert named in the NWS alerts, or "" if none (case-insensitive)."""
    for alert in c.nws_alerts:
        for name in STORM_ALERTS:
            if name.lower() in alert.lower():
                return name
    return ""


UNKNOWN = "unknown"  # recorded when there is no forecast yet (SafetyResult values can't be None)


def _shown(value: float | None) -> float | int | str:
    return UNKNOWN if value is None else value


HOUR = timedelta(hours=1)


def hike_hours(hike: HikeLike | None, c: ConditionsLike) -> list[HourlyLike]:
    """The forecast hours the hike is out in, from start to planned return.

    Empty when there is no hourly data, or when it doesn't cover every hour of the hike: the
    rules then use the whole-day values, as before (never guess the missing hours as safe).
    """
    hourly = list(getattr(c, "hourly", ()) or ())
    if hike is None or not hourly:
        return []
    start, back = hike.start_time, hike.expected_return
    hours = [h for h in hourly if h.time < back and h.time + HOUR > start]
    covered = bool(hours)
    if covered:
        first, last = hours[0].time, hours[-1].time
        covered = (
            first <= start
            and last + HOUR >= back
            and len(hours) == round((last - first) / HOUR) + 1
        )
    return hours if covered else []


def _source(hours: list[HourlyLike]) -> dict[str, Value]:
    """Which weather a rule used, so the explanation and the Reviewer can say so."""
    if hours:
        return {"weather_source": "hourly", "hours_checked": len(hours)}
    return {"weather_source": "day"}


def storm_window(
    trail: Trail, c: ConditionsLike, hike: HikeLike | None = None
) -> RuleResult:
    """Storm alert for the day, thunder during the hike, or rain on an exposed trail.

    With hourly data (D2) only the hours of the hike count, so a morning hike on a day with
    afternoon storms passes. NWS alerts are checked even without a forecast; a day with no
    forecast is flagged by data_fresh, so an unknown rain chance never passes a plan.
    """
    alert = matched_storm_alert(c)
    hours = hike_hours(hike, c)
    if hours:
        rain: int | None = max(h.precip_chance_pct for h in hours)
        thunder: int | None = max(h.thunder_chance_pct for h in hours)
    else:
        rain, thunder = c.precip_chance_pct, None
    wet_and_exposed = (
        trail.storm_exposure and rain is not None and rain >= STORM_PRECIP_PCT
    )
    thundery = thunder is not None and thunder >= THUNDER_PCT
    values: dict[str, Value] = {
        "matched_alert": alert,
        "precip_chance_pct": _shown(rain),
        "precip_limit_pct": STORM_PRECIP_PCT,
        "storm_exposure": int(trail.storm_exposure),
        **_source(hours),
    }
    if hours:
        values |= {"thunder_chance_pct": thunder or 0, "thunder_limit_pct": THUNDER_PCT}
    passed = not alert and not wet_and_exposed and not thundery
    if passed and hike is not None:
        values |= _storm_after_return(trail, c, hike)
    return RuleResult("storm_window", passed, values)


def _storm_after_return(
    trail: Trail, c: ConditionsLike, hike: HikeLike
) -> dict[str, Value]:
    """A warning (not a flag) when thunder is likely soon after the planned return.

    Looks at the hours from the planned return to return + the Check-in grace period (60 min
    for hikes of 3 h or less, else 120), so Safety and the late-hiker alert use the same
    time. Hours that are missing say nothing: unknown is not a reason to warn or to pass.
    """
    hourly = list(getattr(c, "hourly", ()) or ())
    grace = grace_for(hike.start_time, hike.expected_return)
    back, until = hike.expected_return, hike.expected_return + timedelta(minutes=grace)
    late = [
        h
        for h in hourly
        if h.time < until
        and h.time + HOUR > back
        and h.thunder_chance_pct >= THUNDER_PCT
    ]
    if not late:
        return {}
    return {
        "warning": STORM_AFTER_WARNING,
        "storm_from": max(late[0].time, back).isoformat(),
        "back_by": back.isoformat(),
        "grace_minutes": grace,
        "late_thunder_pct": max(h.thunder_chance_pct for h in late),
        "exposed": int(trail.storm_exposure or trail.cliff_exposure),
    }


def fitness_per_hike(trail: Trail, day: date, profile: Profile) -> RuleResult:
    miles, gain = trail.miles_and_gain(day.month)
    score = difficulty_score(miles, gain)
    step = hike_step(profile)
    return RuleResult(
        "fitness_per_hike",
        score <= LADDER[step],
        {
            "difficulty_score": round(score, 1),
            "band_max": _limit(step),
            "fitness_level": profile.fitness_level,
            "experience": profile.experience,
        },
    )


def technical_trail(trail: Trail, c: ConditionsLike, profile: Profile) -> RuleResult:
    unfit = profile.fitness_level in ("beginner", "moderate")
    rain = c.precip_chance_pct
    wet = rain is not None and rain >= TECHNICAL_WET_PCT
    return RuleResult(
        "technical_trail",
        not (trail.technical and (unfit or profile.rarely_hikes or wet)),
        {
            "technical": int(trail.technical),
            "fitness_level": profile.fitness_level,
            "experience": profile.experience,
            "precip_chance_pct": _shown(rain),
            "wet_limit_pct": TECHNICAL_WET_PCT,
        },
    )


def closure(hike: HikeLike, day: date, c: ConditionsLike) -> RuleResult:
    for cl in c.closures:
        started = cl.starts_on is None or cl.starts_on <= day
        not_ended = cl.ends_on is None or day <= cl.ends_on
        if cl.trail_id == hike.trail_id and started and not_ended:
            return RuleResult(
                "closure",
                False,
                {
                    "closure_name": cl.name,
                    "closure_status": cl.status,
                    "starts_on": cl.starts_on.isoformat() if cl.starts_on else "",
                    "ends_on": cl.ends_on.isoformat() if cl.ends_on else "",
                },
            )
    # A road closure with no trail (partial, e.g. Park Loop Road) doesn't block, but every
    # hike reached by that road gets the alert text beside it, so it is never lost.
    road = access_road(hike.trail_id)
    for cl in c.closures:
        started = cl.starts_on is None or cl.starts_on <= day
        not_ended = cl.ends_on is None or day <= cl.ends_on
        if (
            road is not None
            and cl.kind == "road"
            and cl.trail_id is None
            and cl.name == road
            and started
            and not_ended
        ):
            return RuleResult(
                "closure",
                True,
                {
                    "warning": ROAD_ALERT_WARNING,
                    "road": road,
                    "alert_text": quoted_alert(cl.status),
                },
            )
    return RuleResult("closure", True, {})


def _months_text(months: frozenset[int]) -> str:
    return ";".join(str(m) for m in sorted(months))


def season(trail: Trail, day: date) -> RuleResult:
    closed = day.month in trail.closed_months | trail.uncertain_months
    return RuleResult(
        "season",
        not closed,
        {
            "month": day.month,
            "closed_months": _months_text(trail.closed_months),
            "uncertain_months": _months_text(trail.uncertain_months),
        },
    )


def icy(trail: Trail, day: date, profile: Profile) -> RuleResult:
    """Ice next to a cliff edge flags for everyone. Ice elsewhere passes with a warning.

    Beginners are not blocked from icy valley walks (Supriya, Nov 12): they get a warning
    about footing and gear instead. Hard icy trails are still kept from beginners by the
    fitness rules, not by this one.
    """
    icy_now = day.month in trail.icy_months
    values: dict[str, Value] = {
        "month": day.month,
        "icy_months": _months_text(trail.icy_months),
        "cliff_exposure": int(trail.cliff_exposure),
        "fitness_level": profile.fitness_level,
        "experience": profile.experience,
    }
    blocked = icy_now and trail.cliff_exposure
    if icy_now and not blocked:
        values["warning"] = ICY_WARNING
    return RuleResult("icy", not blocked, values)


def heat(hike: HikeLike, c: ConditionsLike) -> RuleResult:
    """Uses the hottest hour of the hike when there is hourly data, else the day's high."""
    hours = hike_hours(hike, c)
    high = max(h.temp_f for h in hours) if hours else c.temp_high_f
    too_hot = high is not None and (
        high >= HEAT_ANY_HIKE_F
        or (high >= HEAT_LONG_HIKE_F and hike.est_duration_minutes > HEAT_LONG_HIKE_MIN)
    )
    return RuleResult(
        "heat",
        not too_hot,
        {
            "temp_high_f": _shown(high),
            "est_duration_minutes": hike.est_duration_minutes,
            "long_hike_limit_f": HEAT_LONG_HIKE_F,
            "any_hike_limit_f": HEAT_ANY_HIKE_F,
            **_source(hours),
        },
    )


def wind(trail: Trail, c: ConditionsLike, hike: HikeLike | None = None) -> RuleResult:
    """Steady wind >= 30 mph, or gusts >= 40 mph, on an exposed trail (team choice, Nov 13).

    Uses the windiest hour of the hike when there is hourly data, else the day's wind.
    Gusts are checked only when the hourly data has them (`gust_mph`, schema 2.2.0; NWS
    doesn't always give one); without them the steady wind decides, as before.
    """
    exposed = trail.cliff_exposure or trail.storm_exposure
    hours = hike_hours(hike, c)
    mph = max(h.wind_mph for h in hours) if hours else c.wind_mph
    gusts = [g for h in hours if (g := getattr(h, "gust_mph", None)) is not None]
    gust = max(gusts) if gusts else None
    windy = (mph is not None and mph >= WIND_MPH) or (
        gust is not None and gust >= WIND_GUST_MPH
    )
    values: dict[str, Value] = {
        "wind_mph": _shown(mph),
        "wind_limit_mph": WIND_MPH,
        "cliff_exposure": int(trail.cliff_exposure),
        "storm_exposure": int(trail.storm_exposure),
        **_source(hours),
    }
    if gust is not None:
        values |= {"gust_mph": gust, "gust_limit_mph": WIND_GUST_MPH}
    return RuleResult("wind", not (exposed and windy), values)


def altitude(trail: Trail, profile: Profile) -> RuleResult:
    return RuleResult(
        "altitude",
        not (
            trail.max_elevation_ft >= ALTITUDE_FT
            and profile.fitness_level == "beginner"
        ),
        {
            "max_elevation_ft": trail.max_elevation_ft,
            "altitude_limit_ft": ALTITUDE_FT,
            "fitness_level": profile.fitness_level,
        },
    )


def tide(trail: Trail, hike: HikeLike | None = None) -> RuleResult:
    """A tidal crossing (Bar Island) must go out AND come back inside one low-tide window.

    Windows come from NOAA predictions (`tools.tides`, Hussain, D5). Without the hike's times
    (the Planner's quick check) or without predictions for the date, a tidal trail is flagged:
    an unknown window is never treated as safe.
    """
    if not trail.needs_low_tide:
        return RuleResult("tide", True, {"needs_low_tide": 0})
    values: dict[str, Value] = {"needs_low_tide": 1, "tide_window_known": 0}
    if hike is None:
        return RuleResult("tide", False, values)
    values |= {
        "start_time": hike.start_time.isoformat(),
        "expected_return": hike.expected_return.isoformat(),
    }
    # The window length lives only in trails.csv; tools.tides reads it by trail ID (#72).
    try:
        values["window_hours"] = window_hours(trail.trail_id)
        window = fits_a_window(hike.start_time, hike.expected_return, trail.trail_id)
        day_windows = crossing_windows(hike.start_time.date(), trail.trail_id)
    except ToolError as e:
        return RuleResult("tide", False, values | {"tide_unknown": str(e)})
    values["tide_window_known"] = 1
    if window is not None:
        return RuleResult(
            "tide",
            True,
            values
            | {
                "low_tide_at": window.low_tide.isoformat(),
                "window_start": window.start.isoformat(),
                "window_end": window.end.isoformat(),
                "source": window.source,
                "fetched_at": window.fetched_at,
            },
        )
    # The windows that start and end that day (not the night ones spilling over from the day
    # before or after), so the Planner and the hiker can see when it would work.
    day = hike.start_time.date()
    tz = hike.start_time.tzinfo
    same_day = [
        w
        for w in day_windows
        if w.start.astimezone(tz).date() == day == w.end.astimezone(tz).date()
    ] or day_windows
    windows = " ".join(
        f"{w.start.astimezone(tz).isoformat()}/{w.end.astimezone(tz).isoformat()}"
        for w in sorted(same_day, key=lambda w: w.start)
    )
    return RuleResult("tide", False, values | {"windows": windows})


# ---- Rules: one day --------------------------------------------------------------------
def fitness_per_day(trails: Sequence[Trail], day: date, profile: Profile) -> RuleResult:
    miles = gain = 0.0
    for trail in trails:
        m, g = trail.miles_and_gain(day.month)
        miles, gain = miles + m, gain + g
    score = difficulty_score(miles, gain)
    step = day_step(profile)
    return RuleResult(
        "fitness_per_day",
        score <= LADDER[step],
        {
            "day_miles": round(miles, 2),
            "day_gain_ft": round(gain),
            "day_score": round(score, 1),
            "day_band_max": _limit(step),
        },
    )


def data_fresh(c: ConditionsLike, day: date, checked_at: datetime) -> RuleResult:
    """Not fixable by the Planner (see NOT_FIXABLE): swapping a hike can't make data fresher."""
    oldest = min(p.fetched_at for p in c.field_provenance.values())
    age = checked_at - oldest
    days_ahead = (day - checked_at.date()).days
    forecast = getattr(c, "forecast_available", True)
    return RuleResult(
        "data_fresh",
        forecast and age <= DATA_MAX_AGE and days_ahead <= FORECAST_DAYS,
        {
            "forecast_available": int(forecast),
            "oldest_fetched_at": oldest.isoformat(),
            "age_hours": round(age.total_seconds() / 3600, 1),
            "max_age_hours": DATA_MAX_AGE.total_seconds() / 3600,
            "days_ahead": days_ahead,
            "forecast_days": FORECAST_DAYS,
        },
    )
