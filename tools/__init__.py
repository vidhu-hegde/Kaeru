"""MCP tools for the Planner and the Conditions agent (Workstream 2, Data and tools). Spec: tools/TOOLS.md.

How other code uses them:

    from tools import TOOL_SPECS, call_tool

    TOOL_SPECS["hike_times"]["input_schema"]   # JSON schema to hand the LLM (llm.ToolSpec)
    call_tool("hike_times", {"trail_id": "yose-mist-vernal",
                             "start_time": "2027-06-12T08:00:00-07:00"})   # -> JSON-ready dict

`call_tool` checks the arguments against the input model first (unknown fields, naive times,
pace range, bad IDs all fail with a plain message) and returns the output model as JSON data.

These are the REAL tools (tools/real.py): every number is measured or calculated by code, and
each answer's provenance says how (e.g. "mcp:hike_times (Tobler)"). They replaced the placeholders
behind the same names, so nothing that calls `call_tool` had to change.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from . import conditions as cond
from . import real as impl
from .models import (
    DaylightLeftInput,
    DrivingTimeInput,
    GetConditionsInput,
    HikeTimesInput,
    ListTrailsInput,
    SunTimesInput,
    WeatherWindowScoreInput,
)
from .trail_data import ToolError

MODE = "real"  # the placeholders (fixed sample numbers) were replaced on Nov 14

_TOOLS: dict[str, tuple[type[BaseModel], Callable[..., Any], str]] = {
    "list_trails": (
        ListTrailsInput,
        impl.list_trails,
        (
            "List the curated trails in a park with distance, climb, difficulty, exposure "
            "flags, overlaps and hazards. Give a date to also get open/recommended/icy for "
            "that date."
        ),
    ),
    "hike_times": (
        HikeTimesInput,
        impl.hike_times,
        (
            "Estimate how long a hike takes (Tobler's hiking function plus rest) and when "
            "the hiker will turn around and be back. Includes any winter access walk."
        ),
    ),
    "sun_times": (
        SunTimesInput,
        impl.sun_times,
        "Sunrise, sunset and minutes of daylight for a park on a date.",
    ),
    "daylight_left": (
        DaylightLeftInput,
        impl.daylight_left,
        "Minutes of daylight left at a given time (negative after sunset).",
    ),
    "get_conditions": (
        GetConditionsInput,
        cond.get_conditions,
        (
            "Weather (NWS, hour by hour), NWS alerts, sunrise/sunset and closures "
            "(campgrounds, trails, roads) for a park on a date. Beyond the ~7-day forecast, "
            "forecast_available is false and the weather values are empty."
        ),
    ),
    "weather_window_score": (
        WeatherWindowScoreInput,
        cond.weather_window_score,
        (
            "Comfort score 0-100 for the weather during a hike (rain, thunder, heat, cold, "
            "wind), with reasons and the worst hour. For ranking start times only: it never "
            "decides what is safe. Null score when there is no forecast yet."
        ),
    ),
    "driving_time": (
        DrivingTimeInput,
        impl.driving_time,
        (
            "Driving minutes and miles to a trailhead, starting from the booked campground "
            "(first hike of the day) or from the previous hike's trailhead."
        ),
    ),
}

TOOL_SPECS: dict[str, dict[str, Any]] = {
    name: {
        "name": name,
        "description": description,
        "input_schema": input_model.model_json_schema(),
    }
    for name, (input_model, _, description) in _TOOLS.items()
}


def call_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Run one tool by name with JSON arguments; return JSON-ready data. Raises ToolError."""
    if name not in _TOOLS:
        raise ToolError(f"unknown tool: {name}")
    input_model, function, _ = _TOOLS[name]
    try:
        args = input_model.model_validate(arguments)
    except ValidationError as e:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}"
            for err in e.errors()
        )
        raise ToolError(f"{name}: invalid arguments: {problems}") from None
    result = function(**dict(args))
    if isinstance(result, list):
        return [item.model_dump(mode="json") for item in result]
    return result.model_dump(mode="json")


__all__ = ["MODE", "TOOL_SPECS", "ToolError", "call_tool"]
