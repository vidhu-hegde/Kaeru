"""Plain-words explanations of safety flags.

These are fixed templates filled with the numbers each rule recorded, so every number in the
explanation came from code. They are the fallback for the LLM explanation (RULES.md: the LLM
only explains a flag) and what the app shows if the LLM call fails. The LLM version is
ai_text.explain_with_ai (shared runner in llm/, prompt prompts/safety_explanation_v1.md).
"""

from __future__ import annotations

import calendar
from collections.abc import Callable, Mapping
from datetime import date, datetime
from functools import cache

from .checker import SafetyCheck
from .rules import RuleResult, Value
from .trails import load_trails


@cache
def _trail_names() -> dict[str, str]:
    try:
        return {tid: trail.name for tid, trail in load_trails().items()}
    except FileNotFoundError:
        return {}


def _names(names: Mapping[str, str] | None) -> Mapping[str, str]:
    """The given trail_id -> name map, or the names from trails.csv."""
    return _trail_names() if names is None else names


def _num(value: object, default: float = 0) -> float:
    return float(value) if isinstance(value, int | float) else default


def _during(v: dict[str, Value]) -> str:
    """' while you're out' when the rule used the hike's hours, else nothing."""
    return " while you're out" if v.get("weather_source") == "hourly" else ""


def _trail(v: dict[str, Value]) -> str:
    return f"{v.get('trail_id', 'this hike')} on {v.get('date', 'this day')}"


TEMPLATES: dict[str, Callable[[dict[str, Value]], str]] = {
    "daylight_buffer": lambda v: (
        f"{_trail(v)} starts before sunrise."
        if isinstance(v["start_minutes_after_sunrise"], int)
        and v["start_minutes_after_sunrise"] < 0
        else f"{_trail(v)} gets back {v['return_minutes_before_sunset']} minutes before "
        f"sunset; we need at least {v['buffer_required_min']} minutes of daylight to spare."
    ),
    "storm_window": lambda v: (
        f"There is a {v['matched_alert']} for the park on {v.get('date', 'this day')}."
        if v["matched_alert"]
        else f"Thunderstorms are possible during {_trail(v)}: up to "
        f"{v['thunder_chance_pct']}% chance while you're out (we stop at "
        f"{v['thunder_limit_pct']}%). An earlier start may avoid them."
        if _num(v.get("thunder_chance_pct")) >= _num(v.get("thunder_limit_pct"), 999)
        else f"{_trail(v)} is on an exposed summit or ridge and the chance of rain is "
        f"{v['precip_chance_pct']}%{_during(v)} (we stop at {v['precip_limit_pct']}%)."
    ),
    "fitness_per_hike": lambda v: (
        f"{_trail(v)} has a difficulty score of {v['difficulty_score']}, above your limit "
        f"of {v['band_max']}."
    ),
    "fitness_per_day": lambda v: (
        f"All hikes on {v.get('date', 'this day')} add up to {v['day_miles']} miles and "
        f"{v['day_gain_ft']} ft of climbing (score {v['day_score']}), above your daily "
        f"limit of {v['day_band_max']}."
    ),
    "technical_trail": lambda v: (
        f"{_trail(v)} has iron rungs and ladders. It needs a fit, regular hiker and dry "
        f"rock (rain chance {v['precip_chance_pct']}%, limit {v['wet_limit_pct']}%)."
    ),
    "closure": lambda v: (
        f"{_trail(v)}: the park lists {v['closure_name']} as '{v['closure_status']}'."
    ),
    "season": lambda v: (
        f"{_trail(v)} is usually closed, or may be closed, in {v['month']}."
    ),
    "icy": lambda v: (
        f"{_trail(v)} is often icy in {v['month']}, which is unsafe next to cliff edges."
    ),
    "heat": lambda v: (
        f"It gets up to {v['temp_high_f']} F during {_trail(v)}, which takes about "
        f"{v['est_duration_minutes']} minutes. An earlier start may be cooler."
        if v.get("weather_source") == "hourly"
        else f"The high is {v['temp_high_f']} F and {_trail(v)} takes about "
        f"{v['est_duration_minutes']} minutes."
    ),
    "wind": lambda v: (
        f"Gusts of up to {v['gust_mph']} mph{_during(v)} on an exposed part of {_trail(v)} "
        f"(we stop at {v['gust_limit_mph']} mph gusts or {v['wind_limit_mph']} mph wind)."
        if _num(v.get("gust_mph")) >= _num(v.get("gust_limit_mph"), 999)
        and _num(v.get("wind_mph")) < _num(v.get("wind_limit_mph"), 999)
        else f"Wind of {v['wind_mph']} mph{_during(v)} on an exposed part of {_trail(v)} "
        f"(we stop at {v['wind_limit_mph']} mph)."
    ),
    "altitude": lambda v: (
        f"{_trail(v)} goes up to {v['max_elevation_ft']:.0f} ft, where altitude sickness can "
        f"start. We don't plan it for beginners."
    ),
    "tide": lambda v: _tide_text(v),
    "data_fresh": lambda v: (
        f"We have no weather data for {v['date']} yet."
        if "missing" in v
        else f"There's no weather forecast for {v['date']} yet (forecasts cover "
        f"{v['forecast_days']} days). We'll check the plan again closer to the day."
        if v.get("forecast_available") == 0
        else f"The weather for {v['date']} may be out of date: it is {v['days_ahead']} days "
        f"away (forecasts cover {v['forecast_days']}) or was fetched {v['age_hours']} hours "
        f"ago. We'll check again closer to the day."
    ),
}


def readable(
    values: Mapping[str, Value], names: Mapping[str, str] | None = None
) -> dict[str, Value]:
    """Values written for people: trail names instead of IDs, "Thu Dec 3" instead of
    2026-12-03, "December" instead of 12, and 200 instead of 200.0. Same numbers, nicer words."""
    v = dict(values)
    if names and isinstance(v.get("trail_id"), str):
        v["trail_id"] = names.get(str(v["trail_id"]), str(v["trail_id"]))
    if isinstance(v.get("date"), str):
        try:
            d = date.fromisoformat(str(v["date"]))
            v["date"] = f"{d:%a %b} {d.day}"
        except ValueError:
            pass
    if isinstance(v.get("month"), int) and 1 <= int(v["month"]) <= 12:
        v["month"] = calendar.month_name[int(v["month"])]
    for key, value in v.items():
        if isinstance(value, float) and value.is_integer():
            v[key] = int(value)
    return v


def explain_result(result: RuleResult, names: Mapping[str, str] | None = None) -> str:
    """Plain words for one failed rule. `names` maps trail IDs to trail names."""
    return TEMPLATES[result.rule_id](readable(result.values, _names(names)))


def explain(check: SafetyCheck, names: Mapping[str, str] | None = None) -> str | None:
    """One sentence per failed rule result, or None when the plan passed."""
    if check.status == "pass":
        return None
    return " ".join(explain_result(r, names) for r in check.failed)


def _join(items: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _icy_note(group: list[dict[str, Value]]) -> str:
    first = group[0]
    trails = _join(
        list(dict.fromkeys(str(v.get("trail_id", "This hike")) for v in group))
    )
    verb = "may be" if len(group) == 1 else "may all be"
    text = (
        f"On {first.get('date', 'this day')}, {trails} {verb} icy in {first['month']}. "
        "Wear shoes with good grip or traction spikes, expect slow and slippery sections, "
        "and turn back if it feels unsafe."
    )
    if first.get("fitness_level") == "beginner" or first.get("experience") == "rarely":
        text += " Take extra care: icy paths are harder when you're new to hiking."
    return text


def _clock(iso: Value) -> str:
    """'11 am', '10:30 am', '1 pm' from an ISO time."""
    t = datetime.fromisoformat(str(iso))
    hour = t.hour % 12 or 12
    minutes = f":{t.minute:02d}" if t.minute else ""
    return f"{hour}{minutes} {'am' if t.hour < 12 else 'pm'}"


def _tide_text(v: dict[str, Value]) -> str:
    """Bar Island: when the bar is safe to cross, from the recorded windows (D5)."""
    hours = _num(v.get("window_hours"), 1.5)
    base = (
        f"{_trail(v)} crosses a sand bar that is only safe about {hours:g} hours either side "
        "of low tide"
    )
    if "start_time" not in v:
        return base + ". Give it a start and return time so we can check the tide."
    if not v.get("tide_window_known"):
        return base + f", and we don't have tide times for {str(v['start_time'])[:10]}."
    out_back = f"{_clock(v['start_time'])} to {_clock(v['expected_return'])}"
    windows = [w.split("/") for w in str(v.get("windows", "")).split() if "/" in w]
    if not windows:
        return base + f", and no window that day fits {out_back}."
    safe = " or ".join(f"{_clock(a)} to {_clock(b)}" for a, b in windows)
    return (
        base + f". Your hike ({out_back}) doesn't fit: go out and come back within one "
        f"window that day: {safe}."
    )


def _storm_after_note(group: list[dict[str, Value]]) -> str:
    notes = []
    for v in group:
        text = (
            f"Thunderstorms are possible from about {_clock(v['storm_from'])} on "
            f"{v.get('date', 'this day')} ({v['late_thunder_pct']}% chance), and your plan has "
            f"you back from {v.get('trail_id', 'this hike')} by {_clock(v['back_by'])}. "
            "If you're running late, head back early rather than push on."
        )
        if v.get("exposed"):
            text += (
                " Get off exposed summits, domes, ridges and ladders before the storm: "
                "lightning is most dangerous there."
            )
        notes.append(text)
    return " ".join(notes)


def _road_alert_note(group: list[dict[str, Value]]) -> str:
    """One note per road per day, naming every hike that starts from it (D3)."""
    by_road: dict[str, list[dict[str, Value]]] = {}
    for v in group:
        by_road.setdefault(str(v["road"]), []).append(v)
    notes = []
    for road, items in by_road.items():
        trails = _join(
            list(dict.fromkeys(str(v.get("trail_id", "this hike")) for v in items))
        )
        notes.append(
            f"On {items[0].get('date', 'this day')}, the park has an alert about {road}, "
            f'the road to {trails}: "{items[0]["alert_text"]}" Part of the road may be '
            "closed, so check that you can drive to the trailhead before you go."
        )
    return " ".join(notes)


# One note per warning kind per day, so a 3-hike day says it once (Sahana's review on #35).
WARNINGS: dict[str, Callable[[list[dict[str, Value]]], str]] = {
    "icy_footing": _icy_note,
    "storm_after_return": _storm_after_note,
    "road_alert": _road_alert_note,
}


def warnings_text(
    check: SafetyCheck, names: Mapping[str, str] | None = None
) -> str | None:
    """Notes to show with the plan even when it passed (e.g. icy footing), or None.

    One note per warning kind per day, with trail names and a readable date. Fixed
    templates, so every number came from code.
    """
    groups: dict[tuple[str, str], list[dict[str, Value]]] = {}
    for r in check.warnings:
        key = (str(r.values["warning"]), str(r.values.get("date", "")))
        groups.setdefault(key, []).append(readable(r.values, _names(names)))
    notes = [WARNINGS[kind](group) for (kind, _day), group in groups.items()]
    return " ".join(notes) or None
