"""Schema 2.2.0: optional wind gusts per hour (Safety, #45) and a gear list per hike day (Planner, #48)."""

import pytest
from contract_helpers import load_example
from pydantic import ValidationError

import schemas
from schemas import Conditions, HikePlan
from schemas.hike_plan import HikeDay


def test_version_is_2_2_0():
    assert schemas.SCHEMA_VERSION == "2.2.0"


def test_old_2_1_0_data_is_rejected():
    data = load_example("hike_plan")
    data["schema_version"] = "2.1.0"
    with pytest.raises(ValidationError):
        HikePlan.model_validate(data)


# ---- gusts ---------------------------------------------------------------


def conditions(**hour_changes):
    data = load_example("conditions")
    data["hourly"][0].update(hour_changes)
    return data


def test_gust_is_optional_and_defaults_to_none():
    data = load_example("conditions")
    for hour in data["hourly"]:
        hour.pop("gust_mph", None)
    got = Conditions.model_validate(data)
    assert all(h.gust_mph is None for h in got.hourly)


def test_a_gust_can_be_given_for_an_hour():
    got = Conditions.model_validate(conditions(wind_mph=12.0, gust_mph=41.5))
    assert got.hourly[0].gust_mph == 41.5


def test_a_gust_left_empty_stays_empty_and_is_not_turned_into_zero():
    got = Conditions.model_validate(conditions(gust_mph=None))
    assert got.hourly[0].gust_mph is None


def test_a_gust_equal_to_the_steady_wind_is_fine():
    got = Conditions.model_validate(conditions(wind_mph=12.0, gust_mph=12.0))
    assert got.hourly[0].gust_mph == 12.0


def test_a_negative_gust_is_rejected():
    with pytest.raises(ValidationError):
        Conditions.model_validate(conditions(gust_mph=-1))


def test_a_gust_below_the_steady_wind_is_rejected_as_a_data_mistake():
    """Usually a units mix-up (km/h against mph). The tool should leave the gust empty instead."""
    with pytest.raises(ValidationError, match="gust"):
        Conditions.model_validate(conditions(wind_mph=20.0, gust_mph=10.0))


# ---- gear ----------------------------------------------------------------


def plan(gear=None):
    data = load_example("hike_plan")
    if gear is None:
        data["days"][0].pop("gear", None)
    else:
        data["days"][0]["gear"] = gear
    return data


def test_gear_is_optional_and_defaults_to_empty():
    assert HikePlan.model_validate(plan()).days[0].gear == ()


def test_a_day_can_carry_a_gear_list():
    got = HikePlan.model_validate(plan(["Rain jacket", "Headlamp"]))
    assert got.days[0].gear == ("Rain jacket", "Headlamp")


def test_gear_survives_json_round_trip():
    got = HikePlan.model_validate(plan(["Rain jacket"]))
    again = HikePlan.model_validate_json(got.model_dump_json())
    assert again == got


@pytest.mark.parametrize("bad", [[""], ["   "], ["Rain jacket", ""]])
def test_empty_gear_items_are_rejected(bad):
    with pytest.raises(ValidationError):
        HikePlan.model_validate(plan(bad))


def test_a_runaway_gear_list_is_rejected():
    with pytest.raises(ValidationError):
        HikePlan.model_validate(plan([f"item {i}" for i in range(41)]))


def test_gear_is_part_of_the_day_and_cannot_be_edited():
    day = HikePlan.model_validate(plan(["Rain jacket"])).days[0]
    assert isinstance(day, HikeDay)
    with pytest.raises(ValidationError):
        day.gear = ("x",)  # type: ignore[misc]
