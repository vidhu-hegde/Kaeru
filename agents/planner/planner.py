"""The Trip Planner: 1 to 3 hikes per day that fit the hiker, with start times.

How a plan is made (all numbers come from the MCP tools, never from an LLM, CLAUDE.md):

1. For each day of the stay, ask `list_trails` which trails are open that day.
2. Drop trails that Safety's single-trail rules would flag anyway (fitness, season, ice next to
   a cliff, iron rungs, altitude, tide, wind, and a closure in that day's `Conditions.closures`),
   using Supriya's own rule functions, so the two can never disagree.
3. Fill the day greedily, trails NPS recommends for that month first: never the same trail
   twice in a trip (the Reviewer's `repeated_trail` rule), no two overlapping trails on one
   day, the day's total within Safety's day limit, and every hike back at least an hour before
   sunset. Drive times and hike times come from `driving_time` and `hike_times`.
   When the day has an hourly forecast, the same hikes are also tried starting 1 and 2 hours
   later, and a clearly more comfortable start (Hussain's `weather_window_score` scoring)
   wins, if every hike is still back before dark. Only the times move, never the trails.
   The score only ranks start times; Safety still decides what is safe.
   A tidal trail (Bar Island) is planned only when the whole hike, out and back, fits one
   low-tide window (Safety's `tide` rule on the hike's times). If the usual start misses the
   window, the hike starts when a later window opens that day; if none fits before dark, or
   there are no tide predictions for the date, the trail is left out.
4. Run Safety's whole `check_plan` on the result. Any hike it flags is dropped and the plan is
   made again (a few rounds at most). Only flags no hike choice can fix (e.g. no forecast yet,
   `NOT_FIXABLE`) are left for the Orchestrator.
5. Add each day's gear list (`HikeDay.gear`, schema 2.2.0).

v1 uses no LLM: choosing is code, so the plan is easy to test and explain. An LLM could later
pick among the safe options or write the "why" text through the shared runner.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any, Protocol

from agents.safety import rules
from agents.safety.checker import check_plan
from agents.safety.rules import NOT_FIXABLE
from agents.safety.rules import Profile as SafetyProfile
from agents.safety.trails import Trail, load_trails
from orchestrator.agents import NoSafeHikes as PortNoSafeHikes
from schemas import HikePlan
from schemas.base import Provenance
from schemas.hike_plan import Hike, HikeDay
from tools import call_tool
from tools.conditions import window_score
from tools.tides import crossing_windows
from tools.trail_data import ToolError
from tools.weather import Forecast, Hour

from .gear import gear_for_day

PARK_OF = {232447: "yose", 232449: "yose", 232508: "acad", 234674: "acad"}

# Pace by fitness. Hike times are already calibrated to NPS times for an average hiker (1.0,
# #42), so slower hikers get a factor above 1 once, not twice. Team choice: Supriya to confirm.
PACE = {"beginner": 1.2, "moderate": 1.1, "good": 1.0, "very_good": 0.9}
RARELY_EXTRA = 0.1  # "rarely hikes" is a little slower again
MAX_PACE = 2.0  # the tool's allowed range is 0.5-2.0

DAY_START = time(8, 0)  # earliest start on a full day (never before sunrise)
ARRIVAL_START = time(12, 30)  # arrival day: campsite check-in is at noon
HOT_START_F = 85  # on a hot day, start at sunrise to hike in the cool
GAP = timedelta(minutes=15)  # between hikes, on top of the drive
# Safety's daylight_buffer rule: back by sunset minus Safety's buffer (read from Safety's
# rules, so the two never drift apart, Supriya on #48).
DAYLIGHT_BUFFER = timedelta(minutes=rules.DAYLIGHT_BUFFER_MIN)
MIN_HIKES = 2  # the task: 2 to 3 hikes a day, when daylight and Safety allow
MAX_HIKES = 3
MAX_ROUNDS = 6  # plan, check, drop flagged hikes, plan again
# Weather comfort (Hussain's `weather_window_score`, 0-100): with an hourly forecast, the day's
# hikes are also tried starting this many minutes later (same trails, same order). A later
# start wins only if every hike still fits before dark and the day's worst hike scores at
# least SCORE_MARGIN higher, so a small difference never moves the plan. Comfort only: Safety
# still decides what is safe.
START_SHIFTS = (0, 60, 120)
SCORE_MARGIN = 10


class NoSafeHikes(PortNoSafeHikes, ValueError):
    """No hike passes the safety rules for this trip. The message is plain words.

    A subclass of the Orchestrator's own `NoSafeHikes` (the port's), so the graph recognises
    it by type, not only by its name (Vidhatri, #103). Still a `ValueError`, as before.
    """


class ProfileLike(Protocol):
    fitness_level: str
    experience: str
    recent_longest_miles: float | None
    recent_climb_ft: float | None


class ReservationLike(Protocol):
    campground_id: int
    arrival_date: date
    departure_date: date


class ConditionsLike(Protocol):
    date: date
    forecast_available: bool
    temp_high_f: float | None
    temp_low_f: float | None
    precip_chance_pct: int | None
    sunrise: datetime
    sunset: datetime


class RequestLike(Protocol):
    trip_id: str
    revision: int
    reservation: ReservationLike
    profile: ProfileLike
    conditions: Sequence[ConditionsLike]
    feedback: Sequence[str]


@dataclass(frozen=True)
class _Ctx:
    """Everything one planning round needs."""

    park: str
    campground_id: int
    profile: SafetyProfile
    pace: float
    conditions: Mapping[date, Any]
    blocked: frozenset[tuple[date | None, str]]  # (day or None = every day, trail_id)
    caps: Mapping[date, int]
    arrival: date


class TripPlanner:
    """Implements the Orchestrator's `TripPlannerAgent` port: `plan(request) -> HikePlan`."""

    def __init__(
        self,
        call: Callable[[str, dict[str, Any]], Any] = call_tool,
        trails: Mapping[str, Trail] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.call = call
        self.trails = trails if trails is not None else load_trails()
        self.clock = clock or (lambda: datetime.now(UTC))

    # ---- the port ----------------------------------------------------------------------
    def plan(self, request: RequestLike) -> HikePlan:
        res = request.reservation
        park = PARK_OF[res.campground_id]
        profile = safety_profile(request.profile)
        conditions = {c.date: c for c in request.conditions}
        days = _stay_days(res.arrival_date, res.departure_date)
        blocked = set(self._blocked_by_feedback(request.feedback, park))
        caps = {d: MAX_HIKES for d in days}

        for _ in range(MAX_ROUNDS):
            ctx = _Ctx(
                park=park,
                campground_id=res.campground_id,
                profile=profile,
                pace=pace_factor(request.profile),
                conditions=conditions,
                blocked=frozenset(blocked),
                caps=dict(caps),
                arrival=res.arrival_date,
            )
            plan_days = self._plan_days(days, ctx)
            if not plan_days:
                raise NoSafeHikes(
                    "We couldn't find a hike that's safe for your fitness and the conditions "
                    "on these dates. Try other dates, or check back closer to the trip."
                )
            check = check_plan(
                plan_days, conditions, profile, self.trails, self.clock()
            )
            changed = False
            for result in check.failed:
                if result.rule_id in NOT_FIXABLE:
                    continue  # e.g. no forecast yet: no hike choice can fix that
                day = date.fromisoformat(str(result.values["date"]))
                trail_id = result.values.get("trail_id")
                if trail_id:
                    blocked.add((day, str(trail_id)))
                else:  # a whole-day rule (e.g. too much for one day): one hike fewer
                    caps[day] = max(0, caps[day] - 1)
                changed = True
            if not changed:
                return HikePlan(
                    trip_id=request.trip_id,
                    revision=request.revision,
                    days=tuple(self._with_gear(d, conditions) for d in plan_days),
                    provenance=Provenance(
                        source="trip planner", fetched_at=self.clock()
                    ),
                )
        raise NoSafeHikes(
            "We couldn't make a plan that passes every safety check for these dates."
        )

    # ---- one round ---------------------------------------------------------------------
    def _plan_days(self, days: Sequence[date], ctx: _Ctx) -> list[HikeDay]:
        out: list[HikeDay] = []
        used: set[str] = set()
        # Not enough different safe trails for 3 a day (e.g. a beginner in December): cap
        # every day at 2 so they're shared out (2 + 2 + 1), not used up early (3 + 2 + 0).
        # With fewer still, leave one trail for each later day (4 trails: 2 + 1 + 1, never an
        # empty last day).
        pool = {
            t.trail_id
            for d in days
            for t in self._candidates(d, ctx, ctx.conditions.get(d))[0]
        }
        if len(pool) < MAX_HIKES * len(days):
            ctx = replace(ctx, caps={d: min(c, MIN_HIKES) for d, c in ctx.caps.items()})
        for i, day in enumerate(days):
            later_days = len(days) - i - 1
            left = len(pool - used)
            if left - later_days < ctx.caps[day]:
                cap = max(1, left - later_days) if ctx.caps[day] else 0
                ctx = replace(ctx, caps={**ctx.caps, day: cap})
            hike_day = self._plan_day(day, ctx, used)
            if hike_day is not None:
                out.append(hike_day)
                used |= {h.trail_id for h in hike_day.hikes}
        return out

    def _plan_day(self, day: date, ctx: _Ctx, used: set[str]) -> HikeDay | None:
        cap = ctx.caps.get(day, MAX_HIKES)
        if cap == 0:
            return None
        cond = ctx.conditions.get(day)
        sunrise, sunset = self._sun(day, ctx.park, cond)
        clock = _day_start(day, ctx.arrival, sunrise, cond)
        latest = sunset - DAYLIGHT_BUFFER

        # A trail is never planned twice in one trip: the Reviewer sends that back
        # (`repeated_trail`), so a repeat could only loop.
        safe, off = self._candidates(day, ctx, cond)
        candidates = [t for t in safe if t.trail_id not in used]
        chosen = self._fill_day(candidates, day, ctx, cap, clock, latest, off)
        chosen = self._best_start(chosen, day, ctx, clock, latest, off, cond)
        return HikeDay(date=day, hikes=tuple(chosen)) if chosen else None

    def _best_start(
        self,
        chosen: list[Hike],
        day: date,
        ctx: _Ctx,
        clock: datetime,
        latest: datetime,
        off: frozenset[str],
        cond: Any,
    ) -> list[Hike]:
        """The same hikes, in the same order, started later when the weather is clearly more
        comfortable then (Hussain's `weather_window_score` scoring, #57).

        Only the start time moves: the trails stay, so a nicer hour never turns a real hike
        into a short walk, and a later start is used only if every hike is still back an hour
        before sunset.
        """
        forecast = _hourly_forecast(cond)
        if forecast is None or not chosen:
            return chosen
        trails = [self.trails[h.trail_id] for h in chosen]
        best, best_comfort = chosen, _comfort(chosen, forecast, ctx.park, day)
        for shift in START_SHIFTS[1:]:
            later = self._fill(
                trails,
                day,
                ctx,
                len(trails),
                clock + timedelta(minutes=shift),
                latest,
                off,
            )
            if len(later) != len(chosen):
                continue  # a hike would no longer be back before dark
            comfort = _comfort(later, forecast, ctx.park, day)
            if _clearly_better(comfort, best_comfort):
                best, best_comfort = later, comfort
        return best

    def _fill_day(
        self,
        candidates: Sequence[Trail],
        day: date,
        ctx: _Ctx,
        cap: int,
        clock: datetime,
        latest: datetime,
        off: frozenset[str],
    ) -> list[Hike]:
        """The day's hikes starting at `clock`."""
        # Trails open but outside NPS's recommended season that month (e.g. Beehive in
        # December) go last, and only to reach 2 hikes, never as a 3rd (Hussain, #48).
        # First try: the most rewarding trails that still fit.
        richest = sorted(candidates, key=lambda t: (t.trail_id in off, -_score(t, day)))
        chosen = self._fill(richest, day, ctx, cap, clock, latest, off)
        if len(chosen) < min(MIN_HIKES, cap):
            # Not enough for the day (often the short arrival afternoon): try again with the
            # shortest trails first, and keep whichever gives more hikes. Safety and daylight
            # still win: if two hikes can't fit before dark, the day gets one.
            shortest = sorted(
                candidates, key=lambda t: (t.trail_id in off, _score(t, day))
            )
            again = self._fill(shortest, day, ctx, cap, clock, latest, off)
            if len(again) > len(chosen):
                chosen = again
        return chosen

    def _fill(
        self,
        ordered: Sequence[Trail],
        day: date,
        ctx: _Ctx,
        cap: int,
        clock: datetime,
        latest: datetime,
        off: frozenset[str] = frozenset(),
    ) -> list[Hike]:
        """Take trails in this order while they fit: no overlaps, within the day limit,
        and back an hour before sunset. Trails in `off` (outside their recommended season)
        only fill the first 2 places."""
        chosen: list[Hike] = []
        chosen_trails: list[Trail] = []
        here: dict[str, Any] = {"campground_id": ctx.campground_id}
        for trail in ordered:
            if len(chosen) >= cap:
                break
            if _overlaps(trail, chosen_trails):
                continue
            if trail.trail_id in off and len(chosen) >= MIN_HIKES:
                continue
            if not rules.fitness_per_day(
                [*chosen_trails, trail], day, ctx.profile
            ).passed:
                continue
            drive = self.call("driving_time", {**here, "trail_id": trail.trail_id})
            start = clock + timedelta(minutes=int(drive["minutes"]))
            times = self.call(
                "hike_times",
                {
                    "trail_id": trail.trail_id,
                    "start_time": start.isoformat(),
                    "pace_factor": ctx.pace,
                },
            )
            hike = _hike(times)
            if trail.needs_low_tide and not rules.tide(trail, hike).passed:
                # Misses the low-tide window: start when a later window opens, or skip.
                hike = self._in_a_tide_window(trail, day, ctx, start, latest)
                if hike is None:
                    continue
            if hike.expected_return > latest:
                continue  # wouldn't be back an hour before sunset
            chosen.append(hike)
            chosen_trails.append(trail)
            clock = hike.expected_return + GAP
            here = {"from_trail_id": trail.trail_id}
        return chosen

    def _in_a_tide_window(
        self, trail: Trail, day: date, ctx: _Ctx, earliest: datetime, latest: datetime
    ) -> Hike | None:
        """The hike started when a later low-tide window opens that day, if it then goes out
        and comes back inside that window (Safety's own `tide` rule decides) and is back an
        hour before sunset. Never earlier than `earliest` (the clock plus the drive), which
        is never before sunrise. None if no window that day fits."""
        try:
            windows = crossing_windows(day, trail.trail_id)
        except ToolError:
            return None  # no predictions for the date: never guess a window
        tz = earliest.tzinfo
        for window in sorted(windows, key=lambda w: w.start):
            start = window.start.astimezone(tz)
            if start <= earliest or start.date() != day or start >= latest:
                continue  # already tried, another day, or too late to be back
            times = self.call(
                "hike_times",
                {
                    "trail_id": trail.trail_id,
                    "start_time": start.isoformat(),
                    "pace_factor": ctx.pace,
                },
            )
            hike = _hike(times)
            if hike.expected_return <= latest and rules.tide(trail, hike).passed:
                return hike
        return None

    def _candidates(
        self, day: date, ctx: _Ctx, cond: Any
    ) -> tuple[list[Trail], frozenset[str]]:
        """The trails that are open and pass Safety's single-trail rules that day, and the
        IDs of those NPS doesn't recommend that month (`recommended_on_date` is False)."""
        listed = self.call(
            "list_trails", {"park_code": ctx.park, "date": day.isoformat()}
        )
        out: list[Trail] = []
        off: set[str] = set()
        for info in listed:
            trail = self.trails.get(info["trail_id"])
            if trail is None or not info.get("open_on_date"):
                continue
            if info.get("recommended_on_date") is False:
                off.add(trail.trail_id)
            if (day, trail.trail_id) in ctx.blocked or (
                None,
                trail.trail_id,
            ) in ctx.blocked:
                continue
            if _single_trail_ok(trail, day, cond, ctx.profile):
                out.append(trail)
        return out, frozenset(off)

    def _with_gear(self, day: HikeDay, conditions: Mapping[date, Any]) -> HikeDay:
        """The day with its gear list. Added after Safety's checks: gear never changes which
        hikes are planned, and the Orchestrator's loop guard ignores it."""
        gear = gear_for_day(day.date, day.hikes, conditions.get(day.date), self.trails)
        # Built again (not model_copy) so the shared format's checks run on the gear list.
        return HikeDay(date=day.date, hikes=day.hikes, gear=gear)

    def _sun(self, day: date, park: str, cond: Any) -> tuple[datetime, datetime]:
        """Sunrise and sunset: from Conditions when we have them (what Safety checks
        against), otherwise from the `sun_times` tool."""
        if cond is not None:
            return cond.sunrise, cond.sunset
        sun = self.call("sun_times", {"park_code": park, "date": day.isoformat()})
        return datetime.fromisoformat(sun["sunrise"]), datetime.fromisoformat(
            sun["sunset"]
        )

    def _blocked_by_feedback(
        self, feedback: Sequence[str], park: str
    ) -> Iterable[tuple[None, str]]:
        """A trail named in Safety's or the Reviewer's feedback isn't used again."""
        text = " ".join(feedback).lower()
        if not text:
            return
        for trail in self.trails.values():
            if trail.park_code == park and (
                trail.trail_id in text or trail.name.lower() in text
            ):
                yield (None, trail.trail_id)


# ---- helpers -----------------------------------------------------------------------------
def safety_profile(profile: ProfileLike) -> SafetyProfile:
    return SafetyProfile(
        fitness_level=profile.fitness_level,  # type: ignore[arg-type]
        experience=profile.experience,  # type: ignore[arg-type]
        recent_longest_miles=profile.recent_longest_miles,
        recent_climb_ft=profile.recent_climb_ft,
    )


def pace_factor(profile: ProfileLike) -> float:
    pace = PACE[profile.fitness_level]
    if profile.experience == "rarely":
        pace += RARELY_EXTRA
    return round(min(pace, MAX_PACE), 2)


def _stay_days(arrival: date, departure: date) -> list[date]:
    """Every day of the stay, arrival to departure: hikes can come before check-in on the
    last day too (the car is packed)."""
    return [arrival + timedelta(days=i) for i in range((departure - arrival).days + 1)]


def _day_start(day: date, arrival: date, sunrise: datetime, cond: Any) -> datetime:
    tz = sunrise.tzinfo
    if day == arrival:
        start = datetime.combine(day, ARRIVAL_START, tz)
    elif (
        cond is not None
        and cond.forecast_available
        and cond.temp_high_f is not None
        and cond.temp_high_f >= HOT_START_F
    ):
        start = sunrise  # hike in the cool of the morning
    else:
        start = datetime.combine(day, DAY_START, tz)
    return max(start, sunrise)


def _single_trail_ok(
    trail: Trail, day: date, cond: Any, profile: SafetyProfile
) -> bool:
    """Safety's rules that depend only on the trail, the day and the hiker.

    The tide rule needs the hike's times, so a tidal trail is checked here only for tide
    predictions that day; `_fill` runs `rules.tide` once the times are known."""
    checks = [
        rules.fitness_per_hike(trail, day, profile),
        rules.season(trail, day),
        rules.icy(trail, day, profile),
        rules.altitude(trail, profile),
    ]
    if trail.needs_low_tide:
        if not _tide_predicted(trail, day):
            return False
    else:
        checks.append(rules.tide(trail))
    if cond is not None:
        checks += [
            rules.technical_trail(trail, cond, profile),
            rules.wind(trail, cond),
            # A trail closed that day (Conditions.closures, e.g. the Glacier Point Road
            # alert) is left out before choosing, with Safety's own closure rule (#57). It
            # reads only the trail ID, not the hike's times. A road alert with no trail
            # passes with a warning, so it is still planned and shown, as Safety does.
            rules.closure(SimpleNamespace(trail_id=trail.trail_id), day, cond),  # type: ignore[arg-type]
        ]
    return all(c.passed for c in checks)


def _tide_predicted(trail: Trail, day: date) -> bool:
    """There are NOAA low-tide windows for this trail on this day (`tools.tides`)."""
    try:
        return bool(crossing_windows(day, trail.trail_id))
    except ToolError:
        return False


def _hourly_forecast(cond: Any) -> Forecast | None:
    """The day's hourly forecast from Conditions, in the form Hussain's scoring reads.

    The score is worked out from the same Conditions Safety checks, not from a second NWS
    download (the `weather_window_score` MCP tool fetches its own), so the two always agree and
    a plan needs no extra web call. None without an hourly forecast (beyond ~7 days, or fake
    weather): then the usual start time is kept.
    """
    if cond is None or not getattr(cond, "forecast_available", False):
        return None
    hourly = getattr(cond, "hourly", ())
    if not hourly:
        return None
    prov = cond.field_provenance.get("hourly")
    return Forecast(
        hours={
            h.time.astimezone(UTC): Hour(
                time=h.time,
                temp_f=h.temp_f,
                precip_chance_pct=h.precip_chance_pct,
                thunder_chance_pct=h.thunder_chance_pct,
                wind_mph=h.wind_mph,
                gust_mph=h.gust_mph,
            )
            for h in hourly
        },
        source=prov.source if prov else "conditions hourly",
        fetched_at=prov.fetched_at if prov else hourly[0].time,
        alerts=(),
    )


def _comfort(
    hikes: Sequence[Hike], forecast: Forecast | None, park: str, day: date
) -> int | None:
    """The day's comfort: the score of its least comfortable hike. None when unknown."""
    if forecast is None or not hikes:
        return None
    scores = []
    for h in hikes:
        try:
            s = window_score(forecast, park, day, h.start_time, h.expected_return).score
        except ToolError:
            return None
        if s is None:
            return None  # some hour has no forecast
        scores.append(s)
    return min(scores)


def _clearly_better(comfort: int | None, best: int | None) -> bool:
    """A later start wins only by SCORE_MARGIN or more; unknown scores never move the plan."""
    return comfort is not None and best is not None and comfort >= best + SCORE_MARGIN


def _score(trail: Trail, day: date) -> float:
    miles, gain = trail.miles_and_gain(day.month)
    return (2 * gain * miles) ** 0.5


def _overlaps(trail: Trail, chosen: Sequence[Trail]) -> bool:
    """Two trails that share ground (Mist Trail routes, Columbia Rock / Upper Yosemite Fall)
    are never planned on the same day. `overlaps_with` comes from trails.csv via the tool."""
    ids = {t.trail_id for t in chosen}
    return any(
        t.trail_id in _overlap_ids(trail) or trail.trail_id in _overlap_ids(t)
        for t in chosen
    ) or (trail.trail_id in ids)


def _overlap_ids(trail: Trail) -> frozenset[str]:
    return _OVERLAPS.get(trail.trail_id, frozenset())


def _hike(times: Mapping[str, Any]) -> Hike:
    """A shared-format Hike, with every number copied from the `hike_times` tool."""
    return Hike(
        trail_id=times["trail_id"],
        name=times["name"],
        distance_miles=times["distance_miles"],
        elevation_gain_ft=times["elevation_gain_ft"],
        est_duration_minutes=times["est_duration_minutes"],
        start_time=times["start_time"],
        turnaround_time=times.get("turnaround_time"),
        expected_return=times["expected_return"],
        provenance=Provenance(**times["provenance"]),
    )


def _load_overlaps() -> dict[str, frozenset[str]]:
    import csv

    from agents.safety.trails import TRAILS_CSV

    with TRAILS_CSV.open(encoding="utf-8", newline="") as f:
        return {
            r["trail_id"]: frozenset(
                x for x in r.get("overlaps_with", "").split(";") if x
            )
            for r in csv.DictReader(f)
        }


_OVERLAPS = _load_overlaps()
