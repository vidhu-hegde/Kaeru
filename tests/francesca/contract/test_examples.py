"""Every valid example must load, survive a JSON round trip, and be immutable."""

import json

import pytest
from contract_helpers import EXAMPLES, load_example
from pydantic import ValidationError

import schemas


def test_all_models_registered():
    assert sorted(schemas.ALL_MODELS) == sorted(EXAMPLES.values())


@pytest.mark.parametrize("file_name,class_name", EXAMPLES.items())
def test_example_validates(file_name, class_name):
    model = schemas.ALL_MODELS[class_name]
    obj = model.model_validate(load_example(file_name))
    assert obj.schema_version == schemas.SCHEMA_VERSION
    assert obj.provenance.source


@pytest.mark.parametrize("file_name,class_name", EXAMPLES.items())
def test_json_round_trip(file_name, class_name):
    model = schemas.ALL_MODELS[class_name]
    obj = model.model_validate(load_example(file_name))
    again = model.model_validate_json(obj.model_dump_json())
    assert again == obj


@pytest.mark.parametrize("file_name,class_name", EXAMPLES.items())
def test_models_are_frozen(file_name, class_name):
    obj = schemas.ALL_MODELS[class_name].model_validate(load_example(file_name))
    with pytest.raises(ValidationError):
        obj.schema_version = "9.9.9"


def test_fixture_files_exist_for_every_model():
    for file_name in EXAMPLES:
        json.loads(
            (schemas_fixture_dir() / f"{file_name}.json").read_text(encoding="utf-8")
        )


def schemas_fixture_dir():
    from contract_helpers import FIXTURE_DIR

    return FIXTURE_DIR


def test_one_trip_id_ties_the_formats_together():
    """Watch, reservation, plan, safety result, review and check-in all use the same `trip_id`."""
    ids = {
        name: load_example(name)["trip_id"]
        for name in (
            "watch",
            "reservation",
            "hike_plan",
            "safety_result",
            "review_result",
            "check_in",
        )
    }
    assert set(ids.values()) == {"t-001"}, ids
