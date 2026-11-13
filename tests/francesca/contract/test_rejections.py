"""Bad data must be rejected, loudly. Each case breaks one valid example in one way."""

import pytest
from contract_helpers import EXAMPLES, load_example
from pydantic import ValidationError

import schemas


def validate(file_name: str, data: dict):
    return schemas.ALL_MODELS[EXAMPLES[file_name]].model_validate(data)


# ---- rules that apply to every model -------------------------------------


@pytest.mark.parametrize("file_name", EXAMPLES)
def test_missing_provenance_rejected(file_name):
    data = load_example(file_name)
    del data["provenance"]
    with pytest.raises(ValidationError):
        validate(file_name, data)


@pytest.mark.parametrize("file_name", EXAMPLES)
def test_naive_fetched_at_rejected(file_name):
    data = load_example(file_name)
    data["provenance"]["fetched_at"] = "2026-11-11T16:00:00"  # no timezone
    with pytest.raises(ValidationError):
        validate(file_name, data)


@pytest.mark.parametrize("file_name", EXAMPLES)
def test_empty_source_rejected(file_name):
    data = load_example(file_name)
    data["provenance"]["source"] = ""
    with pytest.raises(ValidationError):
        validate(file_name, data)


@pytest.mark.parametrize("file_name", EXAMPLES)
def test_unknown_field_rejected(file_name):
    data = load_example(file_name)
    data["surprise"] = 1
    with pytest.raises(ValidationError):
        validate(file_name, data)


@pytest.mark.parametrize("file_name", EXAMPLES)
def test_wrong_schema_version_rejected(file_name):
    data = load_example(file_name)
    data["schema_version"] = "0.0.1"
    with pytest.raises(ValidationError):
        validate(file_name, data)


# ---- rules specific to one model -----------------------------------------


def _set(path: str, value):
    """Return a function that sets data[a][b]... = value (path is 'a.b')."""

    def step(container, key: str):
        return container[int(key)] if isinstance(container, list) else container[key]

    def change(data: dict) -> None:
        keys = path.split(".")
        for key in keys[:-1]:
            data = step(data, key)
        last = keys[-1]
        if isinstance(data, list):
            data[int(last)] = value
        else:
            data[last] = value

    return change


CASES = [
    # Watch
    ("watch", _set("end_date", "2027-06-09"), "watch end before start"),
    ("watch", _set("end_date", "2027-06-10"), "watch end equals start"),
    ("watch", _set("min_nights", 0), "watch min_nights zero"),
    ("watch", _set("min_nights", 30), "watch min_nights longer than the date range"),
    ("watch", _set("campground_ids", [999]), "watch unknown campground"),
    ("watch", _set("campground_ids", []), "watch with no campgrounds"),
    ("watch", _set("quiet_hours.timezone", "Mars/Olympus"), "watch bad timezone"),
    (
        "watch",
        _set("quiet_hours.end", "22:00:00"),
        "watch quiet hours start equals end",
    ),
    ("watch", _set("trip_id", ""), "watch empty trip_id"),
    ("watch", _set("filters.vehicle_length_ft", 0), "watch vehicle length zero"),
    ("watch", _set("filters.equipment", [""]), "watch empty equipment value"),
    # UserProfile
    ("user_profile", _set("fitness_level", "elite"), "profile unknown fitness level"),
    ("user_profile", _set("experience", "daily"), "profile unknown experience"),
    ("user_profile", _set("recent_longest_miles", -1), "profile negative miles"),
    ("user_profile", _set("recent_climb_ft", -5), "profile negative climb"),
    ("user_profile", _set("display_name", ""), "profile empty display name"),
    # Contact
    ("contact", _set("phone", "2075551234"), "contact phone without +1"),
    ("contact", _set("phone", "+442071234567"), "contact non-US phone"),
    ("contact", _set("phone", None), "contact with neither phone nor email"),
    ("contact", _set("email", "not-an-email"), "contact bad email"),
    ("contact", _set("role", "boss"), "contact unknown role"),
    ("contact", _set("relationship", "enemy"), "contact unknown relationship"),
    # Opening
    ("opening", _set("end_date", "2027-06-12"), "opening end equals start"),
    ("opening", _set("nights", 5), "opening nights do not match dates"),
    ("opening", _set("first_seen_at", "2026-11-11T16:05:00"), "opening naive datetime"),
    # Reservation
    (
        "reservation",
        _set("departure_date", "2027-06-12"),
        "reservation departure equals arrival",
    ),
    ("reservation", _set("party_size", 0), "reservation party size zero"),
    (
        "reservation",
        _set("user_confirmed_fields", ["shoe_size"]),
        "reservation unknown confirmed field",
    ),
    # Conditions
    ("conditions", _set("precip_chance_pct", 120), "conditions precipitation over 100"),
    ("conditions", _set("temp_low_f", 90.0), "conditions low above high"),
    (
        "conditions",
        _set("sunset", "2027-06-12T04:00:00-07:00"),
        "conditions sunset before sunrise",
    ),
    (
        "conditions",
        _set("daylight_minutes", 100),
        "conditions daylight does not match sun times",
    ),
    ("conditions", _set("park_code", "zion"), "conditions unknown park"),
    (
        "conditions",
        _set("field_provenance.wind_mph.fetched_at", "2026-11-11T16:00:00"),
        "one value has a naive time",
    ),
    (
        "conditions",
        _set("field_provenance.wind_mph.source", ""),
        "one value has an empty source",
    ),
    (
        "conditions",
        _set(
            "field_provenance.shoe_size",
            {"source": "x", "fetched_at": "2026-11-11T16:00:00Z"},
        ),
        "source given for an unknown value",
    ),
    ("conditions", _set("closures.0.kind", "volcano"), "unknown closure kind"),
    (
        "conditions",
        _set("closures.0.ends_on", "2027-05-01"),
        "closure ends before it starts",
    ),
    (
        "conditions",
        _set("closures.0.provenance.fetched_at", "2026-11-11T16:02:00"),
        "closure with a naive time",
    ),
    ("conditions", _set("closures.0.status", ""), "closure with an empty status"),
    (
        "conditions",
        _set("closures.0.trail_id", "mist-trail"),
        "closure trail_id not a real trail ID",
    ),
    ("conditions", _set("closures.0.campground_id", 999), "closure unknown campground"),
    # HikePlan
    ("hike_plan", _set("days", []), "hike plan with no days"),
    ("hike_plan", _set("days.0.hikes", []), "hike day with no hikes"),
    (
        "hike_plan",
        _set("days.0.hikes.0.expected_return", "2027-06-12T07:00:00-07:00"),
        "return before start",
    ),
    ("hike_plan", _set("days.0.hikes.0.distance_miles", 0), "hike distance zero"),
    (
        "hike_plan",
        _set("days.0.hikes.0.start_time", "2027-06-12T08:00:00"),
        "hike naive start",
    ),
    ("hike_plan", _set("revision", 0), "plan revision zero"),
    (
        "hike_plan",
        _set("days.0.hikes.0.trail_id", "mist-trail"),
        "hike trail_id not a real trail ID",
    ),
    (
        "hike_plan",
        _set("days.0.hikes.0.trail_id", "zion-angels-landing"),
        "hike trail in another park",
    ),
    # SafetyResult
    ("safety_result", _set("plan_revision", 0), "safety plan revision zero"),
    ("safety_result", _set("status", "pass"), "status pass while a rule failed"),
    ("safety_result", _set("status", "maybe"), "unknown status"),
    # CheckIn
    ("check_in", _set("status", "checked_in"), "checked in without a time"),
    (
        "check_in",
        _set("checked_in_at", "2027-06-12T10:30:00-07:00"),
        "pending with a check-in time",
    ),
    ("check_in", _set("grace_minutes", -5), "negative grace"),
    # Alert
    ("alert", _set("link", None), "campsite alert without link"),
    (
        "alert",
        _set("link", "http://www.recreation.gov/x"),
        "campsite alert with non-https link",
    ),
    ("alert", _set("channel", "pigeon"), "unknown channel"),
    ("alert", _set("kind", "gossip"), "unknown alert kind"),
    # ReviewResult
    ("review_result", _set("verdict", "maybe"), "unknown verdict"),
    ("review_result", _set("reason", None), "send_back without a reason"),
    ("review_result", _set("reason", ""), "send_back with an empty reason"),
    ("review_result", _set("round_number", 0), "round number zero"),
    ("review_result", _set("round_number", 4), "plan sent back a fourth time"),
    ("review_result", _set("plan_revision", 0), "review plan revision zero"),
    # Event
    ("event", _set("type", "AlertSent"), "event type does not match its payload"),
    ("event", _set("type", "Nonsense"), "unknown event type"),
]


@pytest.mark.parametrize("file_name,change,why", CASES, ids=[c[2] for c in CASES])
def test_bad_example_rejected(file_name, change, why):
    data = load_example(file_name)
    change(data)
    with pytest.raises(ValidationError):
        validate(file_name, data)


def test_hike_day_with_four_hikes_rejected():
    data = load_example("hike_plan")
    data["days"][0]["hikes"] = data["days"][0]["hikes"] * 4
    with pytest.raises(ValidationError):
        validate("hike_plan", data)


def test_safety_flag_with_all_rules_passing_rejected():
    data = load_example("safety_result")
    for rule in data["rule_results"]:
        rule["passed"] = True
    with pytest.raises(ValidationError):  # status is still "flag"
        validate("safety_result", data)


def test_late_hiker_alert_does_not_need_a_link():
    data = load_example("alert")
    data["kind"] = "late_hiker"
    data["link"] = None
    assert validate("alert", data).link is None


def test_reservation_confirmed_only_when_every_field_confirmed():
    data = load_example("reservation")
    assert validate("reservation", data).is_fully_confirmed
    data["user_confirmed_fields"] = ["confirmation_no"]
    assert not validate("reservation", data).is_fully_confirmed


def test_conditions_value_without_its_own_source_rejected():
    for field in (
        "temp_high_f",
        "temp_low_f",
        "precip_chance_pct",
        "wind_mph",
        "nws_alerts",
        "sunrise",
        "sunset",
        "daylight_minutes",
    ):
        data = load_example("conditions")
        del data["field_provenance"][field]
        with pytest.raises(ValidationError, match=field):
            validate("conditions", data)


def test_conditions_without_field_provenance_rejected():
    data = load_example("conditions")
    del data["field_provenance"]
    with pytest.raises(ValidationError):
        validate("conditions", data)


def test_closure_without_provenance_rejected():
    data = load_example("conditions")
    del data["closures"][0]["provenance"]
    with pytest.raises(ValidationError):
        validate("conditions", data)


def test_conditions_closures_are_optional_and_open_ended_closure_is_valid():
    data = load_example("conditions")
    assert validate("conditions", data).closures[0].ends_on is None
    data["closures"] = []
    assert validate("conditions", data).closures == ()


@pytest.mark.parametrize(
    "file_name,path",
    [
        ("reservation", "trip_id"),
        ("hike_plan", "revision"),
        ("safety_result", "trip_id"),
        ("safety_result", "plan_revision"),
        ("review_result", "trip_id"),
        ("review_result", "plan_revision"),
        ("review_result", "round_number"),
        ("review_result", "verdict"),
        ("conditions", "forecast_available"),
    ],
)
def test_required_field_missing_rejected(file_name, path):
    data = load_example(file_name)
    del data[path]
    with pytest.raises(ValidationError):
        validate(file_name, data)


def test_safety_result_old_plan_id_name_is_gone():
    data = load_example("safety_result")
    data["plan_id"] = data["trip_id"]
    with pytest.raises(ValidationError):
        validate("safety_result", data)


# ---- review loop ---------------------------------------------------------


def test_review_approved_needs_no_reason():
    data = load_example("review_result")
    data["verdict"], data["reason"] = "approved", None
    assert validate("review_result", data).verdict == "approved"


def test_review_escalate_needs_a_reason_and_can_be_round_four():
    data = load_example("review_result")
    data["verdict"], data["round_number"] = "escalate", 4
    assert validate("review_result", data).round_number == 4
    data["reason"] = None
    with pytest.raises(ValidationError):
        validate("review_result", data)


def test_review_send_back_allowed_in_rounds_one_to_three():
    for n in (1, 2, 3):
        data = load_example("review_result")
        data["round_number"] = n
        assert validate("review_result", data).round_number == n


# ---- events added for the Orchestrator -------------------------------------

NEW_EVENTS = [
    ("ReservationConfirmed", "reservation"),
    ("HikeStarted", "check_in"),
    ("PlanReviewed", "review_result"),
]


@pytest.mark.parametrize("event_type,payload_file", NEW_EVENTS)
def test_new_event_types_carry_their_payload(event_type, payload_file):
    data = load_example("event")
    data["type"], data["payload"] = event_type, load_example(payload_file)
    assert validate("event", data).type == event_type


@pytest.mark.parametrize("event_type,payload_file", NEW_EVENTS)
def test_new_event_types_reject_the_wrong_payload(event_type, payload_file):
    data = load_example("event")  # payload is an Opening
    data["type"] = event_type
    with pytest.raises(ValidationError):
        validate("event", data)


# ---- closures: campground or trail ------------------------------------------


def test_campground_closure_can_name_a_campground():
    data = load_example("conditions")
    data["closures"] = [
        {
            "kind": "campground",
            "name": "North Pines",
            "status": "Closed for the season",
            "campground_id": 232449,
            "trail_id": None,
            "starts_on": "2026-10-26",
            "ends_on": "2027-04-21",
            "provenance": {"source": "nps", "fetched_at": "2026-11-11T16:02:00Z"},
        }
    ]
    assert validate("conditions", data).closures[0].campground_id == 232449


# ---- no forecast beyond ~7 days ---------------------------------------------

WEATHER = ("temp_high_f", "temp_low_f", "precip_chance_pct", "wind_mph")


def _without_forecast(data: dict) -> dict:
    data["forecast_available"] = False
    for field in WEATHER:
        data[field] = None
        del data["field_provenance"][field]
    data["hourly"] = []  # no forecast means no hourly values either
    del data["field_provenance"]["hourly"]
    return data


def test_conditions_without_a_forecast_is_valid():
    c = validate("conditions", _without_forecast(load_example("conditions")))
    assert c.forecast_available is False
    assert c.temp_high_f is None and c.daylight_minutes > 0  # sun times still computed


def test_forecast_available_true_requires_all_weather_values():
    for field in WEATHER:
        data = load_example("conditions")
        data[field] = None
        with pytest.raises(ValidationError):
            validate("conditions", data)


def test_no_forecast_rejects_weather_values_and_their_sources():
    data = _without_forecast(load_example("conditions"))
    data["wind_mph"] = 5.0
    with pytest.raises(ValidationError):
        validate("conditions", data)
    data = _without_forecast(load_example("conditions"))
    data["field_provenance"]["wind_mph"] = {
        "source": "nws",
        "fetched_at": "2026-11-11T16:00:00Z",
    }
    with pytest.raises(ValidationError):
        validate("conditions", data)


def test_no_forecast_still_needs_sources_for_sun_times_and_alerts():
    for field in ("nws_alerts", "sunrise", "sunset", "daylight_minutes"):
        data = _without_forecast(load_example("conditions"))
        del data["field_provenance"][field]
        with pytest.raises(ValidationError, match=field):
            validate("conditions", data)


# ---- Watch.trip_id, equipment filters, UserProfile and Contact -------------


def test_watch_trip_id_is_optional():
    data = load_example("watch")
    del data["trip_id"]
    assert validate("watch", data).trip_id is None


def test_watch_equipment_filters_are_optional():
    data = load_example("watch")
    del data["filters"]["equipment"]
    del data["filters"]["vehicle_length_ft"]
    watch = validate("watch", data)
    assert watch.filters.equipment == ()
    assert watch.filters.vehicle_length_ft is None


def test_watch_keeps_equipment_exactly_as_written():
    """The data has a stray backtick in 'LARGE TENT OVER 9X12`'; values are compared as-is."""
    data = load_example("watch")
    data["filters"]["equipment"] = ["LARGE TENT OVER 9X12`"]
    assert validate("watch", data).filters.equipment == ("LARGE TENT OVER 9X12`",)


def test_contact_with_only_an_email_is_valid():
    data = load_example("contact")
    data["phone"], data["email"] = None, "sam@example.com"
    assert validate("contact", data).email == "sam@example.com"


def test_profile_without_recent_hikes_is_valid():
    data = load_example("user_profile")
    data["recent_longest_miles"] = data["recent_climb_ft"] = None
    assert validate("user_profile", data).recent_longest_miles is None


# ---- event payload states (review of PR #4) ---------------------------------


def _event_with(event_type: str, payload_file: str, **changes):
    data = load_example("event")
    payload = load_example(payload_file)
    payload.update(changes)
    data["type"], data["payload"] = event_type, payload
    return data


def test_reservation_confirmed_needs_every_field_confirmed():
    data = _event_with(
        "ReservationConfirmed", "reservation", user_confirmed_fields=["party_size"]
    )
    with pytest.raises(ValidationError):
        validate("event", data)


def test_hike_started_needs_a_pending_check_in():
    for status, extra in (
        ("overdue", {}),
        ("escalated", {}),
        ("checked_in", {"checked_in_at": "2027-06-12T15:00:00Z"}),
    ):
        data = _event_with("HikeStarted", "check_in", status=status, **extra)
        with pytest.raises(ValidationError):
            validate("event", data)


def test_check_in_overdue_needs_an_overdue_check_in():
    with pytest.raises(ValidationError):
        validate("event", _event_with("CheckInOverdue", "check_in"))  # pending
    ok = validate("event", _event_with("CheckInOverdue", "check_in", status="overdue"))
    assert ok.type == "CheckInOverdue"
