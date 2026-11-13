"""Plain-words explanations of safety flags.

These are fixed templates filled with the numbers each rule recorded, so every number in the
explanation came from code. They are the fallback for the LLM explanation (RULES.md: the LLM
only explains a flag) and what the app shows if the LLM call fails. The LLM version will go
through the shared runner in llm/ once it exists, with its prompt in prompts/.
"""

from __future__ import annotations

from collections.abc import Callable

from .checker import SafetyCheck
from .rules import RuleResult, Value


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
        f"There is a {v['matched_alert']} for the park on {v['date']}."
        if v["matched_alert"]
        else f"{_trail(v)} is on an exposed summit or ridge and the chance of rain is "
        f"{v['precip_chance_pct']}% (we stop at {v['precip_limit_pct']}%)."
    ),
    "fitness_per_hike": lambda v: (
        f"{_trail(v)} has a difficulty score of {v['difficulty_score']}, above your limit "
        f"of {v['band_max']}."
    ),
    "fitness_per_day": lambda v: (
        f"All hikes on {v['date']} add up to {v['day_miles']} miles and "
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
        f"{_trail(v)} is usually closed, or may be closed, in month {v['month']}."
    ),
    "icy": lambda v: (
        f"{_trail(v)} is often icy in month {v['month']}, which is unsafe next to cliff edges."
    ),
    "heat": lambda v: (
        f"The high is {v['temp_high_f']} F and {_trail(v)} takes about "
        f"{v['est_duration_minutes']} minutes."
    ),
    "wind": lambda v: (
        f"Wind of {v['wind_mph']} mph on an exposed part of {_trail(v)} "
        f"(we stop at {v['wind_limit_mph']} mph)."
    ),
    "altitude": lambda v: (
        f"{_trail(v)} goes up to {v['max_elevation_ft']:.0f} ft, where altitude sickness can "
        f"start. We don't plan it for beginners."
    ),
    "tide": lambda v: (
        f"{_trail(v)} can only be crossed near low tide, and we don't have tide times yet."
    ),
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


def explain_result(result: RuleResult) -> str:
    return TEMPLATES[result.rule_id](result.values)


WARNINGS: dict[str, Callable[[dict[str, Value]], str]] = {
    "icy_footing": lambda v: (
        f"{_trail(v)} may be icy in month {v['month']}. Wear shoes with good grip or "
        "traction spikes, expect slow and slippery sections, and turn back if it feels unsafe."
        + (
            " Take extra care: icy paths are harder when you're new to hiking."
            if v.get("fitness_level") == "beginner" or v.get("experience") == "rarely"
            else ""
        )
    ),
}


def warnings_text(check: SafetyCheck) -> str | None:
    """One sentence per warning on a passing rule (e.g. icy footing), or None if there are none.

    Shown to the user with the plan. Fixed templates, so every number came from code.
    """
    notes = [WARNINGS[str(r.values["warning"])](r.values) for r in check.warnings]
    return " ".join(notes) or None


def explain(check: SafetyCheck) -> str | None:
    """One sentence per failed rule result, or None when the plan passed."""
    if check.status == "pass":
        return None
    return " ".join(explain_result(r) for r in check.failed)
