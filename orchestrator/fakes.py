"""Fake but VALID data for the stubs and the tests.

Everything here is a real shared format, validated by Pydantic, so the same objects can be fed
to the real Safety Checker and Reviewer. Trail numbers are copied from data/clean/trails.csv
(Mirror Lake and Cook's Meadow), so the real Reviewer's 2% number check passes. The values are
invented test inputs, not predictions.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from schemas import (
    Conditions,
    Contact,
    Hike,
    HikeDay,
    HikePlan,
    Opening,
    Provenance,
    Reservation,
    RuleResult,
    SafetyResult,
    UserProfile,
    Watch,
)
from schemas.base import SCHEMA_VERSION

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)  # a fixed "now" for deterministic tests
PARK_TZ = {
    "yose": ZoneInfo("America/Los_Angeles"),
    "acad": ZoneInfo("America/New_York"),
}

# (trail_id, name, distance_miles, elevation_gain_ft, est_duration_minutes) from trails.csv
FAKE_TRAILS = (
    ("yose-mirror-lake", "Mirror Lake (to lake and back)", 1.78, 192, 75),
    ("yose-cooks-meadow", "Cook's Meadow Loop", 0.94, 0, 30),
    ("yose-lower-yosemite-fall", "Lower Yosemite Fall Loop", 0.96, 89, 40),
)


def prov(source: str = "fake", at: datetime = NOW) -> Provenance:
    return Provenance(source=source, fetched_at=at)


def make_profile(fitness: str = "moderate", experience: str = "monthly") -> UserProfile:
    return UserProfile(
        user_id="user-1",
        display_name="Alex",
        fitness_level=fitness,  # type: ignore[arg-type]
        experience=experience,  # type: ignore[arg-type]
        recent_longest_miles=5,
        recent_climb_ft=800,
        provenance=prov("fake intake"),
    )


def make_contacts(emergency: int = 1) -> tuple[Contact, ...]:
    """The user's own contact (campsite alerts) plus up to two emergency contacts."""
    people = (
        ("contact-1", "Mom", "+12075550101"),
        ("contact-2", "Sam", "+12075550102"),
    )
    me = Contact(
        contact_id="user-1",
        user_id="user-1",
        role="self",
        name="Alex",
        phone="+12075550100",
        provenance=prov("fake intake"),
    )
    others = tuple(
        Contact(
            contact_id=cid,
            user_id="user-1",
            role="emergency",
            name=name,
            relationship="parent",
            phone=phone,
            informed=True,
            provenance=prov("fake intake"),
        )
        for cid, name, phone in people[:emergency]
    )
    return (me, *others)


def make_watch(watch_id: str = "w-1") -> Watch:
    return Watch(
        watch_id=watch_id,
        nickname="December pines trip",
        campground_ids=(232447,),
        start_date=date(2026, 12, 3),
        end_date=date(2026, 12, 6),
        min_nights=2,
        contact_ref="user-1",
        provenance=prov("fake watch"),
    )


def make_opening(watch_id: str = "w-1", seq: int = 1) -> Opening:
    return Opening(
        opening_id=f"{watch_id}|88|2026-12-03|2026-12-05|{seq}",
        watch_id=watch_id,
        campground_id=232447,
        campsite_id="88",
        site_name="031",
        loop="Upper Pines",
        site_type="STANDARD NONELECTRIC",
        start_date=date(2026, 12, 3),
        end_date=date(2026, 12, 5),
        nights=2,
        first_seen_at=NOW,
        provenance=prov("fake availability"),
    )


ALL_FIELDS = (
    "confirmation_no",
    "campground_id",
    "site_name",
    "arrival_date",
    "departure_date",
    "party_size",
)


def make_reservation(
    trip_id: str = "t-1",
    confirmed: tuple[str, ...] = ALL_FIELDS,
    arrival: date = date(2026, 12, 3),
    departure: date = date(2026, 12, 5),
) -> Reservation:
    return Reservation(
        trip_id=trip_id,
        confirmation_no="0461928374-1",
        campground_id=232447,
        site_name="031",
        arrival_date=arrival,
        departure_date=departure,
        party_size=2,
        user_confirmed_fields=confirmed,
        provenance=prov("fake booking email"),
    )


BOOKING_EMAIL = (
    "Your reservation is confirmed. Confirmation number: 0461928374-1. "
    "Campground: Upper Pines. Site: 031. Arrive 12/03/2026, depart 12/05/2026. Party size: 2."
)


def make_conditions(
    day: date, park: str = "yose", at: datetime = NOW, storm: bool = False
) -> Conditions:
    tz = PARK_TZ[park]
    sunrise = datetime(day.year, day.month, day.day, 7, 0, tzinfo=tz)
    sunset = datetime(day.year, day.month, day.day, 16, 55, tzinfo=tz)
    p = prov("fake nws", at)
    return Conditions(
        park_code=park,  # type: ignore[arg-type]
        date=day,
        forecast_available=True,
        temp_high_f=48.0,
        temp_low_f=30.0,
        precip_chance_pct=70 if storm else 10,
        wind_mph=6.0,
        nws_alerts=("Winter Storm Warning",) if storm else (),
        sunrise=sunrise,
        sunset=sunset,
        daylight_minutes=int((sunset - sunrise).total_seconds() // 60),
        field_provenance={
            k: p
            for k in (
                "temp_high_f",
                "temp_low_f",
                "precip_chance_pct",
                "wind_mph",
                "nws_alerts",
                "sunrise",
                "sunset",
                "daylight_minutes",
            )
        },
        provenance=p,
    )


def make_plan(
    trip_id: str = "t-1",
    revision: int = 1,
    days: tuple[date, ...] = (date(2026, 12, 4),),
    trail_index: int = 0,
    start_hour: int = 9,
) -> HikePlan:
    """One hike per listed day. `trail_index`/`start_hour` let tests make different plans."""
    tz = PARK_TZ["yose"]
    out = []
    for i, day in enumerate(days):
        tid, name, miles, gain, minutes = FAKE_TRAILS[
            (trail_index + i) % len(FAKE_TRAILS)
        ]
        start = datetime(day.year, day.month, day.day, start_hour, 0, tzinfo=tz)
        out.append(
            HikeDay(
                date=day,
                hikes=(
                    Hike(
                        trail_id=tid,
                        name=name,
                        distance_miles=miles,
                        elevation_gain_ft=float(gain),
                        est_duration_minutes=minutes,
                        start_time=start,
                        expected_return=start + timedelta(minutes=minutes),
                        provenance=prov("mcp:hike_times (Tobler)"),
                    ),
                ),
            )
        )
    return HikePlan(
        trip_id=trip_id,
        revision=revision,
        days=tuple(out),
        provenance=prov("fake planner"),
    )


def make_safety(plan: HikePlan, flag: tuple[str, ...] = ()) -> SafetyResult:
    rules = ("daylight_buffer", "storm_window", "fitness_per_hike", "data_fresh")
    results = tuple(
        RuleResult(rule_id=r, passed=r not in flag, values={}) for r in rules
    )
    return SafetyResult(
        trip_id=plan.trip_id,
        plan_revision=plan.revision,
        status="flag" if flag else "pass",
        rule_results=results,
        explanation="Fake explanation for a flagged rule." if flag else None,
        provenance=prov("fake safety"),
    )


assert SCHEMA_VERSION == "2.1.0", "fakes.py was written for schema 2.1.0; update it"
