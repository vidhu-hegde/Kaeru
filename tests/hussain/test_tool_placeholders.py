"""Placeholder tools (tools/TOOLS.md): right names, shapes, provenance and input checks. Offline."""

import json
from datetime import datetime, timedelta

import pytest

from tools import MODE, TOOL_SPECS, ToolError, call_tool

PLANNER_TOOLS = {
    "list_trails",
    "hike_times",
    "sun_times",
    "daylight_left",
    "driving_time",
}


def test_tool_names_match_the_planner_allow_list() -> None:
    # Same set as PLANNER_TOOLS in llm/policy.py (#23).
    assert set(TOOL_SPECS) == PLANNER_TOOLS
    assert MODE == "placeholder"


def test_specs_are_valid_json_schemas_for_the_runner() -> None:
    for name, spec in TOOL_SPECS.items():
        assert spec["name"] == name and spec["description"]
        schema = spec["input_schema"]
        assert schema["type"] == "object" and schema["properties"]
        json.dumps(schema)  # must be plain JSON


def test_every_answer_is_marked_placeholder() -> None:
    answers = [
        *call_tool("list_trails", {"park_code": "yose"}),
        call_tool(
            "hike_times",
            {"trail_id": "yose-mist-vernal", "start_time": "2027-06-12T08:00:00-07:00"},
        ),
        call_tool("sun_times", {"park_code": "acad", "date": "2027-06-12"}),
        call_tool(
            "daylight_left",
            {
                "park_code": "yose",
                "date": "2027-06-12",
                "time": "2027-06-12T15:00:00-07:00",
            },
        ),
        call_tool(
            "driving_time", {"campground_id": 232447, "trail_id": "yose-mist-vernal"}
        ),
    ]
    for answer in answers:
        assert answer["provenance"]["source"] == "mcp:placeholder"
        assert answer["provenance"]["fetched_at"]


def test_list_trails_uses_the_real_trail_list() -> None:
    yose = call_tool("list_trails", {"park_code": "yose"})
    acad = call_tool("list_trails", {"park_code": "acad"})
    assert len(yose) == 15 and len(acad) == 15
    assert all(t["trail_id"].startswith("yose-") for t in yose)
    assert yose[0]["open_on_date"] is None  # no date given
    dated = call_tool("list_trails", {"park_code": "acad", "date": "2027-07-04"})
    assert all(t["open_on_date"] is True and t["access_extra_on_date"] for t in dated)


def test_hike_times_maps_onto_hike_and_adds_up() -> None:
    out = call_tool(
        "hike_times",
        {
            "trail_id": "yose-mist-vernal",
            "start_time": "2027-06-12T08:00:00-07:00",
            "pace_factor": 1.25,
        },
    )
    for field in (
        "trail_id",
        "distance_miles",
        "elevation_gain_ft",
        "est_duration_minutes",
        "start_time",
        "turnaround_time",
        "expected_return",
        "provenance",
    ):
        assert field in out  # the Hike fields in schemas/hike_plan.py
    start = datetime.fromisoformat(out["start_time"])
    back = datetime.fromisoformat(out["expected_return"])
    assert back - start == timedelta(minutes=out["est_duration_minutes"])
    assert out["est_duration_minutes"] % 5 == 0
    assert out["pace_factor"] == 1.25
    assert out["turnaround_time"] is not None  # out-and-back trail


def test_loops_have_no_turnaround() -> None:
    out = call_tool(
        "hike_times",
        {
            "trail_id": "acad-jordan-pond-path",
            "start_time": "2027-06-12T08:00:00-04:00",
        },
    )
    assert out["turnaround_time"] is None


def test_answers_use_the_park_time_zone() -> None:
    # A UTC start time comes back in Yosemite time (-07:00 in June).
    out = call_tool(
        "hike_times",
        {"trail_id": "yose-taft-point", "start_time": "2027-06-12T15:00:00+00:00"},
    )
    assert out["start_time"].endswith("-07:00")
    sun = call_tool("sun_times", {"park_code": "acad", "date": "2027-01-10"})
    assert sun["sunrise"].endswith("-05:00")


def test_daylight_left_can_be_negative_after_sunset() -> None:
    out = call_tool(
        "daylight_left",
        {
            "park_code": "yose",
            "date": "2027-06-12",
            "time": "2027-06-12T18:00:00-07:00",
        },
    )
    assert out["minutes_left"] == -60


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        (
            "hike_times",
            {"trail_id": "yose-foo", "start_time": "2027-06-12T08:00:00-07:00"},
            "unknown trail_id",
        ),
        (
            "hike_times",
            {"trail_id": "yose-mist-vernal", "start_time": "2027-06-12T08:00:00"},
            "timezone",
        ),
        (
            "hike_times",
            {
                "trail_id": "yose-mist-vernal",
                "start_time": "2027-06-12T08:00:00-07:00",
                "pace_factor": 3,
            },
            "pace_factor",
        ),
        (
            "hike_times",
            {"trail_id": "Mist Trail", "start_time": "2027-06-12T08:00:00-07:00"},
            "trail_id",
        ),
        ("list_trails", {"park_code": "zion"}, "park_code"),
        ("list_trails", {"park_code": "yose", "extra": 1}, "extra"),
        (
            "driving_time",
            {"campground_id": 232447, "trail_id": "acad-beehive"},
            "not in the same park",
        ),
        (
            "driving_time",
            {"campground_id": 1, "trail_id": "yose-mist-vernal"},
            "campground_id",
        ),
        ("no_such_tool", {}, "unknown tool"),
    ],
)
def test_bad_input_fails_with_a_plain_message(
    name: str, arguments: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        call_tool(name, arguments)
