"""The Planner tools (tools/TOOLS.md): names, shapes, provenance and input checks. Offline."""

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
    # PLANNER_TOOLS is the same set as in llm/policy.py (#23). Tools 5 and 6 came with the
    # Conditions agent; weather_window_score goes on the Planner's list too (T5, Vidhatri).
    assert set(TOOL_SPECS) == PLANNER_TOOLS | {"get_conditions", "weather_window_score"}
    assert MODE == "real"


def test_specs_are_valid_json_schemas_for_the_runner() -> None:
    for name, spec in TOOL_SPECS.items():
        assert spec["name"] == name and spec["description"]
        schema = spec["input_schema"]
        assert schema["type"] == "object" and schema["properties"]
        json.dumps(schema)  # must be plain JSON


def test_every_answer_says_which_tool_made_it() -> None:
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
        assert answer["provenance"]["source"].startswith("mcp:")
        assert "placeholder" not in answer["provenance"]["source"]
        assert answer["provenance"]["fetched_at"]


def test_list_trails_uses_the_real_trail_list() -> None:
    yose = call_tool("list_trails", {"park_code": "yose"})
    acad = call_tool("list_trails", {"park_code": "acad"})
    assert len(yose) == 15 and len(acad) == 15
    assert all(t["trail_id"].startswith("yose-") for t in yose)
    assert yose[0]["open_on_date"] is None  # no date given
    dated = call_tool("list_trails", {"park_code": "acad", "date": "2027-07-04"})
    falcon_closures = {"acad-precipice", "acad-flying-mountain"}
    assert all(t["access_extra_on_date"] for t in dated)
    assert {t["trail_id"] for t in dated if not t["open_on_date"]} == falcon_closures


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
            "time": "2027-06-12T21:21:00-07:00",
        },
    )
    # Yosemite sunset on Jun 12, 2027 is 20:21, so 21:21 is 60 min after.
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


# ---------- real trail data (Sahana and Vidhatri on #25) ----------


def _by_id(trails: list[dict]) -> dict[str, dict]:
    return {t["trail_id"]: t for t in trails}


def test_list_trails_returns_the_real_trail_columns() -> None:
    yose = _by_id(call_tool("list_trails", {"park_code": "yose"}))
    acad = _by_id(call_tool("list_trails", {"park_code": "acad"}))
    # Beginner filtering is testable: there are easy trails in both parks.
    assert any(t["difficulty"] == "easy" for t in yose.values())
    assert any(t["difficulty"] == "easy" for t in acad.values())
    assert acad["acad-beehive"]["technical"] is True
    assert acad["acad-beehive"]["difficulty"] == "hard"
    assert set(yose["yose-vernal-footbridge"]["overlaps_with"]) == {
        "yose-mist-vernal",
        "yose-mist-nevada",
    }
    assert yose["yose-mist-vernal"]["distance_miles"] == 2.96
    assert yose["yose-sentinel-dome"]["storm_exposure"] is True
    assert acad["acad-ship-harbor"]["hazards"] == []  # "none listed by NPS"


def test_on_date_answers_use_safetys_season_rule() -> None:
    december = _by_id(
        call_tool("list_trails", {"park_code": "yose", "date": "2026-12-03"})
    )
    assert (
        december["yose-taft-point"]["open_on_date"] is False
    )  # Glacier Point Road closed
    assert (
        december["yose-mist-vernal"]["open_on_date"] is False
    )  # Mist Trail closed in winter
    assert december["yose-bridalveil-fall"]["open_on_date"] is True
    assert december["yose-bridalveil-fall"]["icy_on_date"] is True
    assert december["yose-grizzly-giant"]["access_extra_on_date"] == {
        "miles": 4.0,
        "gain_ft": 500,
    }
    # May is an "uncertain" month for Glacier Point Road: counted as closed, like Safety does.
    may = _by_id(call_tool("list_trails", {"park_code": "yose", "date": "2027-05-15"}))
    assert may["yose-sentinel-dome"]["open_on_date"] is False
    # Falcon nesting closures: Precipice and the Valley Cove part of Flying Mountain are
    # closed in July (and August counts as closed until NPS announces the reopening).
    july = _by_id(call_tool("list_trails", {"park_code": "acad", "date": "2027-07-04"}))
    august = _by_id(
        call_tool("list_trails", {"park_code": "acad", "date": "2027-08-10"})
    )
    september = _by_id(
        call_tool("list_trails", {"park_code": "acad", "date": "2027-09-10"})
    )
    for tid in ("acad-precipice", "acad-flying-mountain"):
        assert july[tid]["open_on_date"] is False, tid
        assert august[tid]["open_on_date"] is False, tid
        assert september[tid]["open_on_date"] is True, tid
    # Open but outside NPS's recommended seasons: Beehive in January.
    january = _by_id(
        call_tool("list_trails", {"park_code": "acad", "date": "2027-01-10"})
    )
    assert january["acad-beehive"]["open_on_date"] is True
    assert january["acad-beehive"]["recommended_on_date"] is False


def test_hike_times_adds_the_winter_access_walk_and_name() -> None:
    winter = call_tool(
        "hike_times",
        {"trail_id": "yose-grizzly-giant", "start_time": "2027-01-10T09:00:00-08:00"},
    )
    summer = call_tool(
        "hike_times",
        {"trail_id": "yose-grizzly-giant", "start_time": "2027-07-10T09:00:00-07:00"},
    )
    assert winter["name"] == "Grizzly Giant Loop (Mariposa Grove)"
    assert (winter["distance_miles"], winter["elevation_gain_ft"]) == (5.87, 822)
    assert winter["access_extra_included"] is True
    assert (summer["distance_miles"], summer["elevation_gain_ft"]) == (1.87, 322)
    assert summer["access_extra_included"] is False
    assert winter["est_duration_minutes"] > summer["est_duration_minutes"]


def test_driving_between_trailheads() -> None:
    leg = call_tool(
        "driving_time",
        {"from_trail_id": "yose-mist-vernal", "trail_id": "yose-taft-point"},
    )
    assert (
        leg["from_trail_id"] == "yose-mist-vernal" and leg["from_campground_id"] is None
    )
    assert leg["minutes"] > 0
    same = call_tool(
        "driving_time",
        {"from_trail_id": "yose-sentinel-dome", "trail_id": "yose-taft-point"},
    )
    assert (same["minutes"], same["miles"]) == (0, 0.0)  # shared trailhead
    camp = call_tool(
        "driving_time", {"campground_id": 232447, "trail_id": "yose-mist-vernal"}
    )
    assert camp["from_campground_id"] == 232447 and camp["from_trail_id"] is None


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"trail_id": "yose-taft-point"}, "exactly one"),
        (
            {
                "trail_id": "yose-taft-point",
                "campground_id": 232447,
                "from_trail_id": "yose-mist-vernal",
            },
            "exactly one",
        ),
        (
            {"trail_id": "acad-beehive", "from_trail_id": "yose-mist-vernal"},
            "not in the same park",
        ),
    ],
)
def test_driving_needs_one_start_in_the_same_park(
    arguments: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        call_tool("driving_time", arguments)


# ---------- shared formats (#4) ----------


def test_tools_use_the_shared_provenance() -> None:
    import schemas.base
    from tools import models

    assert models.Provenance is schemas.base.Provenance


def test_a_non_tool_source_is_rejected() -> None:
    from datetime import UTC

    from pydantic import ValidationError

    from schemas.base import Provenance
    from tools.models import DrivingTime

    with pytest.raises(ValidationError, match="must start with 'mcp:'"):
        DrivingTime(
            from_campground_id=232447,
            trail_id="yose-mist-vernal",
            minutes=5,
            miles=1.0,
            provenance=Provenance(
                source="data/clean/trails.csv", fetched_at=datetime.now(UTC)
            ),
        )


def test_hike_times_drops_straight_into_a_shared_hike() -> None:
    from schemas.hike_plan import Hike

    out = call_tool(
        "hike_times",
        {"trail_id": "yose-mist-vernal", "start_time": "2027-06-12T08:00:00-07:00"},
    )
    hike = Hike(**{field: out[field] for field in Hike.model_fields})
    assert hike.trail_id == "yose-mist-vernal"
    assert hike.provenance.source.startswith("mcp:")
