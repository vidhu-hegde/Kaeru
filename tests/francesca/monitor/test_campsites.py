"""Campsite facts (type, loop, size, equipment) come from Hussain's data/clean/campsites.csv."""

from __future__ import annotations

import pytest

from monitor.campsites import DEFAULT_PATH, CampsiteInfo, load_campsites

HEADER = (
    "campsite_id,campground_id,site_name,loop,site_type,type_of_use,latitude,longitude,"
    "reservable,accessible,site_access,max_people,min_people,max_vehicles,"
    "max_vehicle_length_ft,allowed_equipment,pets_allowed,campfire_allowed,shade,"
    "checkin_time,checkout_time,source_url,fetched_at\n"
)


def write(tmp_path, *rows: str):
    path = tmp_path / "campsites.csv"
    path.write_text(HEADER + "\n".join(rows) + "\n")
    return path


def row(**kw) -> str:
    v = {
        "id": "162", "cg": "232447", "name": "216", "loop": "Upper Pines",
        "type": "RV NONELECTRIC", "acc": "False", "maxp": "6", "minp": "",
        "len": "27", "eq": "RV; Trailer; SMALL TENT",
    }  # fmt: skip
    v.update(kw)
    return (
        f"{v['id']},{v['cg']},{v['name']},{v['loop']},{v['type']},Overnight,37.7,-119.5,"
        f"True,{v['acc']},,{v['maxp']},{v['minp']},2,{v['len']},{v['eq']},"
        "True,True,Yes,12:00 PM,12:00 PM,https://x,2026-11-10 23:08 UTC"
    )


def test_a_row_becomes_a_campsite_info(tmp_path):
    got = load_campsites(write(tmp_path, row()))["162"]
    assert got == CampsiteInfo(
        campsite_id="162",
        campground_id=232447,
        site_name="216",
        loop="Upper Pines",
        site_type="RV NONELECTRIC",
        accessible=False,
        max_people=6,
        min_people=None,
        max_vehicle_length_ft=27,
        equipment=("RV", "Trailer", "SMALL TENT"),
    )


def test_blank_numbers_are_unknown_not_zero(tmp_path):
    got = load_campsites(write(tmp_path, row(maxp="", len="", eq="")))["162"]
    assert got.max_people is None
    assert got.max_vehicle_length_ft is None
    assert got.equipment == ()


def test_accessible_true_is_read(tmp_path):
    assert load_campsites(write(tmp_path, row(acc="True")))["162"].accessible is True


def test_two_rows_with_the_same_id_are_an_error(tmp_path):
    with pytest.raises(ValueError, match="162"):
        load_campsites(write(tmp_path, row(), row()))


def test_a_missing_file_is_an_error_not_an_empty_table(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_campsites(tmp_path / "nope.csv")


def test_the_real_file_loads_and_covers_the_sampled_sites():
    sites = load_campsites(DEFAULT_PATH)
    assert len(sites) == 841
    assert {s.campground_id for s in sites.values()} == {
        232447,
        232449,
        232508,
        234674,
    }
    assert (
        sites["100"].site_name == "044"
    )  # the Upper Pines site seen in the real answer
