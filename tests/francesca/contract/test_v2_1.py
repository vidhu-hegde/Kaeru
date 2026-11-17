"""Schema 2.1.0: hourly weather, ConfirmationResult, and the extra Alert kinds."""

import copy
from typing import get_args

import pytest
from contract_helpers import load_example
from pydantic import ValidationError

import schemas
from schemas import Alert, Conditions, ConfirmationResult


def hours(*times):
    return [
        {
            "time": t,
            "temp_f": 60.0,
            "precip_chance_pct": 10,
            "thunder_chance_pct": 0,
            "wind_mph": 5.0,
        }
        for t in times
    ]


def conditions(**changes):
    data = load_example("conditions")
    data.update(changes)
    return data


# ---- hourly weather ------------------------------------------------------


def test_version_is_at_least_2_1_0():
    assert schemas.SCHEMA_VERSION >= "2.1.0"  # the 2.1.0 formats are still there


def test_conditions_with_hourly_values_validates():
    c = Conditions.model_validate(conditions())
    assert len(c.hourly) == 3
    assert c.hourly[0].thunder_chance_pct == 0


def test_hourly_is_optional_and_needs_no_source_when_empty():
    data = conditions(hourly=[])
    del data["field_provenance"]["hourly"]
    assert Conditions.model_validate(data).hourly == ()


def test_hourly_needs_its_own_source():
    data = conditions()
    del data["field_provenance"]["hourly"]
    with pytest.raises(ValidationError):
        Conditions.model_validate(data)


def test_source_for_missing_hourly_rejected():
    with pytest.raises(ValidationError):
        Conditions.model_validate(conditions(hourly=[]))  # provenance still lists it


def test_hourly_must_be_empty_without_a_forecast():
    data = conditions()
    for name in ("temp_high_f", "temp_low_f", "precip_chance_pct", "wind_mph"):
        data[name] = None
        del data["field_provenance"][name]
    data["forecast_available"] = False
    with pytest.raises(ValidationError):
        Conditions.model_validate(data)  # hourly still set
    data["hourly"] = []
    del data["field_provenance"]["hourly"]
    assert Conditions.model_validate(data).hourly == ()


@pytest.mark.parametrize(
    "change,why",
    [
        (lambda h: h[0].update(thunder_chance_pct=101), "thunder over 100"),
        (lambda h: h[0].update(thunder_chance_pct=-1), "thunder below 0"),
        (lambda h: h[0].update(precip_chance_pct=101), "rain over 100"),
        (lambda h: h[0].update(wind_mph=-1), "negative wind"),
        (lambda h: h[0].update(time="2027-06-12T08:00:00"), "naive time"),
        (lambda h: h[0].update(time="2027-06-12T08:30:00-07:00"), "not on the hour"),
        (lambda h: h[0].update(time="2027-06-13T08:00:00-07:00"), "other day"),
        (lambda h: h[1].update(time=h[0]["time"]), "duplicate hour"),
        (lambda h: h.reverse(), "hours out of order"),
        (lambda h: h[0].update(surprise=1), "unknown field"),
    ],
    ids=lambda x: x if isinstance(x, str) else "",
)
def test_bad_hourly_rejected(change, why):
    data = conditions()
    change(data["hourly"])
    with pytest.raises(ValidationError):
        Conditions.model_validate(data)


# ---- ConfirmationResult ----------------------------------------------------

ALL_SIX = {
    "confirmation_no": "7000123456",
    "campground_id": 232447,
    "site_name": "Site 031",
    "arrival_date": "2027-06-12",
    "departure_date": "2027-06-14",
    "party_size": 4,
}


def result(**changes):
    data = load_example("confirmation_result")
    data.update(changes)
    return data


def ok_result():
    return result(
        status="ok",
        fields=copy.deepcopy(ALL_SIX),
        source_text={name: f"text for {name}" for name in ALL_SIX},
        missing=[],
        message="I read everything. Please check each field.",
    )


def test_ask_user_example_validates():
    r = ConfirmationResult.model_validate(load_example("confirmation_result"))
    assert r.missing == ("site_name", "party_size")


def test_ok_result_with_all_six_fields_validates():
    assert ConfirmationResult.model_validate(ok_result()).status == "ok"


def test_not_a_reservation_has_no_fields():
    data = result(
        status="not_a_reservation",
        fields={},
        source_text={},
        missing=[],
        message="This email is not a campground booking.",
    )
    assert ConfirmationResult.model_validate(data).fields.confirmation_no is None


def test_unsupported_campground_result_validates():
    data = result(
        status="unsupported_campground",
        fields={"confirmation_no": "7000123456"},
        source_text={"confirmation_no": "Confirmation #: 7000123456"},
        missing=[
            "campground_id",
            "site_name",
            "arrival_date",
            "departure_date",
            "party_size",
        ],
        message="That campground is not one we cover yet.",
    )
    assert ConfirmationResult.model_validate(data).status == "unsupported_campground"


def _ok(**changes):
    data = ok_result()
    data.update(changes)
    return data


BAD_RESULTS = [
    ("ok but a field is missing", lambda: _ok(fields={**ALL_SIX, "party_size": None})),
    ("ok but lists missing", lambda: _ok(missing=["party_size"])),
    ("ask_user without missing", lambda: result(missing=[])),
    ("missing disagrees with found fields", lambda: result(missing=["site_name"])),
    (
        "missing an unknown field",
        lambda: result(missing=["site_name", "party_size", "shoe_size"]),
    ),
    ("field without its source text", lambda: result(source_text={})),
    (
        "source text for a field not found",
        lambda: result(
            source_text={
                **load_example("confirmation_result")["source_text"],
                "party_size": "4 people",
            }
        ),
    ),
    (
        "empty source text",
        lambda: result(
            source_text={
                **load_example("confirmation_result")["source_text"],
                "confirmation_no": "",
            }
        ),
    ),
    (
        "not_a_reservation with fields",
        lambda: result(status="not_a_reservation", missing=[]),
    ),
    ("empty message", lambda: result(message="")),
    ("unknown status", lambda: result(status="maybe")),
    (
        "departure before arrival",
        lambda: result(
            fields={
                **load_example("confirmation_result")["fields"],
                "departure_date": "2027-06-10",
            }
        ),
    ),
    ("party size zero", lambda: _ok(fields={**ALL_SIX, "party_size": 0})),
    (
        "campground we do not cover",
        lambda: _ok(fields={**ALL_SIX, "campground_id": 111}),
    ),
    ("unknown field", lambda: result(fields={"shoe_size": 9})),
    ("no trip_id", lambda: {k: v for k, v in result().items() if k != "trip_id"}),
]


@pytest.mark.parametrize(
    "make", [b[1] for b in BAD_RESULTS], ids=[b[0] for b in BAD_RESULTS]
)
def test_bad_confirmation_result_rejected(make):
    with pytest.raises(ValidationError):
        ConfirmationResult.model_validate(make())


# ---- Alert kinds -----------------------------------------------------------

SAFETY_KINDS = {"late_hiker", "checkin_reminder", "all_clear", "off_route_warning"}


def alert(kind, **changes):
    data = load_example("alert")
    data.update(kind=kind, link=None, **changes)
    return data


@pytest.mark.parametrize("kind", sorted(SAFETY_KINDS))
def test_safety_alert_kinds_validate_without_a_link(kind):
    a = Alert.model_validate(alert(kind, channel="sms"))
    assert a.kind == kind
    assert a.bypasses_quiet_hours is True


def test_campsite_alert_respects_quiet_hours_and_still_needs_a_link():
    assert Alert.model_validate(load_example("alert")).bypasses_quiet_hours is False
    with pytest.raises(ValidationError):
        Alert.model_validate(alert("campsite_opening"))


def test_alert_kinds_are_exactly_these_five():
    kinds = set(get_args(Alert.model_fields["kind"].annotation))
    assert kinds == SAFETY_KINDS | {"campsite_opening"}


def test_check_in_monitor_kinds_are_all_valid_alert_kinds():
    """The Check-in Monitor's message kinds must map 1:1 onto Alert.kind."""
    monitor = pytest.importorskip("agents.checkin.monitor")
    alert_kinds = set(get_args(Alert.model_fields["kind"].annotation))
    assert set(get_args(monitor.MessageKind)) <= alert_kinds
