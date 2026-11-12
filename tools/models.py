"""Input and output models for the MCP tools (see tools/TOOLS.md).

Same rules as the shared formats in schemas/: frozen, unknown fields rejected, timezone-aware
datetimes, and a `provenance` whose `source` starts with "mcp:".

`Provenance` is a copy of `schemas.base.Provenance` until PR #4 (shared formats) is merged;
then this module imports it from there instead. The fields are identical.
"""

from __future__ import annotations

from datetime import date as Date
from datetime import timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

ParkCode = Literal["yose", "acad"]
CampgroundId = Literal[232447, 232449, 232508, 234674]
TrailId = Annotated[str, StringConstraints(pattern=r"^(yose|acad)-[a-z0-9-]+$")]
NonEmptyStr = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
Difficulty = Literal["easy", "moderate", "hard"]

PARK_TIMEZONES: dict[str, ZoneInfo] = {
    "yose": ZoneInfo("America/Los_Angeles"),
    "acad": ZoneInfo("America/New_York"),
}
CAMPGROUND_PARK: dict[int, str] = {
    232447: "yose",
    232449: "yose",
    232508: "acad",
    234674: "acad",
}


class Part(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Provenance(Part):
    """Where a value came from and when. Every tool's source starts with "mcp:"."""

    source: NonEmptyStr
    fetched_at: AwareDatetime

    @model_validator(mode="after")
    def _from_a_tool(self) -> Provenance:
        if not self.source.startswith("mcp:"):
            raise ValueError("tool provenance source must start with 'mcp:'")
        return self


# ---------- inputs (the JSON schema of each is what the LLM sees) ----------


class ListTrailsInput(Part):
    park_code: ParkCode = Field(
        description="Park: 'yose' (Yosemite) or 'acad' (Acadia)."
    )
    date: Date | None = Field(
        default=None,
        description="Optional hike date (YYYY-MM-DD). Fills open_on_date and the other *_on_date fields.",
    )


class HikeTimesInput(Part):
    trail_id: TrailId = Field(
        description="Trail ID from list_trails, e.g. 'yose-mist-vernal'."
    )
    start_time: AwareDatetime = Field(
        description="Start time with a timezone offset, e.g. 2027-06-12T08:00:00-07:00."
    )
    pace_factor: float = Field(
        default=1.0,
        ge=0.5,
        le=2.0,
        description="Moving-time multiplier set by the Planner's code from fitness (1.0 = average).",
    )


class SunTimesInput(Part):
    park_code: ParkCode
    date: Date


class DaylightLeftInput(Part):
    park_code: ParkCode
    date: Date
    time: AwareDatetime = Field(
        description="The time to measure from, with a timezone offset."
    )


class DrivingTimeInput(Part):
    trail_id: TrailId = Field(description="Trail whose trailhead you drive TO.")
    campground_id: CampgroundId | None = Field(
        default=None,
        description="Start at the booked campground (first hike of the day). Give this OR from_trail_id.",
    )
    from_trail_id: TrailId | None = Field(
        default=None,
        description="Start at the previous hike's trailhead. Give this OR campground_id.",
    )

    @model_validator(mode="after")
    def _exactly_one_start(self) -> DrivingTimeInput:
        if (self.campground_id is None) == (self.from_trail_id is None):
            raise ValueError("give exactly one of campground_id or from_trail_id")
        return self


# ---------- outputs ----------


class AccessExtra(Part):
    miles: float = Field(ge=0)
    gain_ft: int = Field(ge=0)


class TrailInfo(Part):
    trail_id: TrailId
    name: NonEmptyStr
    distance_miles: float = Field(gt=0)
    elevation_gain_ft: int = Field(ge=0)
    difficulty: Difficulty
    technical: bool
    cliff_exposure: bool
    storm_exposure: bool
    overlaps_with: tuple[TrailId, ...] = ()
    hazards: tuple[str, ...] = ()
    trailhead_lat: float
    trailhead_lon: float
    # Filled only when a date is given; None otherwise.
    open_on_date: bool | None = None
    recommended_on_date: bool | None = None
    icy_on_date: bool | None = None
    access_extra_on_date: AccessExtra | None = None
    provenance: Provenance


class HikeTimes(Part):
    """Maps onto schemas.hike_plan.Hike (distance, climb, duration, start, turnaround, return)."""

    trail_id: TrailId
    name: NonEmptyStr
    distance_miles: float = Field(gt=0)
    elevation_gain_ft: int = Field(ge=0)
    access_extra_included: bool
    pace_factor: float = Field(ge=0.5, le=2.0)
    moving_minutes: int = Field(gt=0)
    rest_minutes: int = Field(ge=0)
    est_duration_minutes: int = Field(gt=0)
    start_time: AwareDatetime
    turnaround_time: AwareDatetime | None = None
    expected_return: AwareDatetime
    provenance: Provenance

    @model_validator(mode="after")
    def _times_add_up(self) -> HikeTimes:
        if self.expected_return - self.start_time != timedelta(
            minutes=self.est_duration_minutes
        ):
            raise ValueError(
                "expected_return must equal start_time + est_duration_minutes"
            )
        if self.est_duration_minutes < self.moving_minutes + self.rest_minutes:
            raise ValueError("est_duration_minutes is shorter than moving + rest")
        if self.turnaround_time is not None and not (
            self.start_time < self.turnaround_time < self.expected_return
        ):
            raise ValueError(
                "turnaround_time must be between start_time and expected_return"
            )
        return self


class SunTimes(Part):
    park_code: ParkCode
    date: Date
    sunrise: AwareDatetime
    sunset: AwareDatetime
    daylight_minutes: int = Field(ge=0)
    provenance: Provenance

    @model_validator(mode="after")
    def _consistent(self) -> SunTimes:
        if self.sunset <= self.sunrise:
            raise ValueError("sunset must be after sunrise")
        if self.daylight_minutes != int(
            (self.sunset - self.sunrise).total_seconds() // 60
        ):
            raise ValueError("daylight_minutes does not match sunrise and sunset")
        return self


class DaylightLeft(Part):
    park_code: ParkCode
    time: AwareDatetime
    sunset: AwareDatetime
    minutes_left: int  # negative when `time` is after sunset
    provenance: Provenance


class DrivingTime(Part):
    from_campground_id: CampgroundId | None = None
    from_trail_id: TrailId | None = None
    trail_id: TrailId
    minutes: int = Field(ge=0)
    miles: float = Field(ge=0)
    provenance: Provenance
