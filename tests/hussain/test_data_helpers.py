"""Unit tests for the small helpers in the data scripts. Offline: no API calls."""

import math

import build_campground_tables as bct
import build_trails as bt
import common
import fetch_usgs_elevation as usgs
import pytest

# ---------- common.py ----------


def test_campground_ids_are_our_four() -> None:
    assert set(common.CAMPGROUNDS) == {232447, 232449, 232508, 234674}
    assert {c["park_code"] for c in common.CAMPGROUNDS.values()} == {"yose", "acad"}


def test_load_key_prefers_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_TEST_KEY", "abc123")
    assert common.load_key("SOME_TEST_KEY") == "abc123"


def test_load_key_missing_stops_with_clear_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NOT_A_REAL_KEY", raising=False)
    with pytest.raises(SystemExit, match="NOT_A_REAL_KEY is missing"):
        common.load_key("NOT_A_REAL_KEY")


# ---------- build_campground_tables.py ----------

SITE = {
    "ATTRIBUTES": [
        {"AttributeName": "Max Num of People", "AttributeValue": "6"},
        {"AttributeName": "Pets Allowed", "AttributeValue": "Yes"},
        {"AttributeName": "Shade", "AttributeValue": "  "},
    ]
}


def test_attr_reads_value_and_treats_blank_as_missing() -> None:
    assert bct.attr(SITE, "Max Num of People") == "6"
    assert bct.attr(SITE, "Shade") is None
    assert bct.attr(SITE, "Not There") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Yes", True),
        ("no", False),
        ("true", True),
        ("FALSE", False),
        ("maybe", None),
        (None, None),
    ],
)
def test_yes_no(value: str | None, expected: bool | None) -> None:
    assert bct.yes_no(value) is expected


def test_to_int_zero_can_mean_unknown() -> None:
    assert bct.to_int("27") == 27
    assert bct.to_int("0") == 0
    assert bct.to_int("0", zero_means_unknown=True) is None
    assert bct.to_int("") is None


def test_km_between_one_degree_of_latitude() -> None:
    assert bct.km_between(37.0, -119.0, 38.0, -119.0) == pytest.approx(111.2, abs=0.2)


def test_first_closure_finds_fully_closed_period_only() -> None:
    hours = [
        {
            "exceptions": [
                {
                    "name": "Half day",
                    "startDate": "2026-07-04",
                    "endDate": "2026-07-04",
                    "exceptionHours": {
                        "monday": "Closed",
                        "tuesday": "9:00AM - 5:00PM",
                    },
                },
                {
                    "name": "Winter",
                    "startDate": "2026-10-26",
                    "endDate": "2027-04-21",
                    "exceptionHours": {"monday": "Closed", "tuesday": "Closed"},
                },
            ]
        }
    ]
    assert bct.first_closure(hours) == ("2026-10-26", "2027-04-21", "Winter")
    assert bct.first_closure([]) == (None, None, None)


# ---------- build_trails.py ----------


def test_climb_flat_profile_is_zero() -> None:
    assert bt.climb_and_descent([4000.0] * 20) == (0.0, 0.0)


def test_climb_simple_up_and_down() -> None:
    up, down = bt.climb_and_descent([100.0, 200.0, 300.0, 200.0, 100.0])
    assert (up, down) == (200.0, 200.0)


def test_climb_ignores_small_wiggles() -> None:
    # Noise of +/- 4 ft (below the 10 ft threshold) must not add any climb.
    noisy = [500.0 + (4 if i % 2 else -4) for i in range(50)]
    assert bt.climb_and_descent(noisy) == (0.0, 0.0)


def test_out_and_back_climb_counts_the_return() -> None:
    # 1000 ft up one way: a round trip climbs 1000 ft (and descends 1000 ft).
    one_way = [4000.0 + 100 * i for i in range(11)]
    up, down = bt.climb_and_descent(one_way + one_way[::-1])
    assert up == pytest.approx(1000) and down == pytest.approx(1000)


def test_difficulty_matches_nps_shenandoah_example() -> None:
    # NPS example: 10 miles with 2,200 ft of climb scores 209.8 (Very Strenuous) -> our "hard".
    level, score, _ = bt.difficulty(10, 2200, technical=False)
    assert score == pytest.approx(209.8, abs=0.1)
    assert level == "hard"


@pytest.mark.parametrize(
    ("miles", "gain", "expected"),
    [(1.0, 50, "easy"), (2.0, 1000, "moderate"), (7.2, 2700, "hard")],
)
def test_difficulty_bands(miles: float, gain: float, expected: str) -> None:
    assert bt.difficulty(miles, gain, technical=False)[0] == expected


def test_never_easier_than_the_nps_label() -> None:
    # Vernal Fall footbridge: short and steep, the formula says easy but NPS says Moderate.
    level, _, reason = bt.difficulty(1.73, 493, technical=False, nps_label="Moderate")
    assert level == "moderate"
    assert "raised to NPS rating" in reason
    # A range takes its harder end.
    assert bt.nps_level("Easy to Moderate") == "moderate"
    assert bt.nps_level("Moderate to Strenuous") == "hard"
    # An easier NPS label never lowers our rating.
    assert bt.difficulty(7.2, 2700, technical=False, nps_label="Easy")[0] == "hard"


def test_technical_trails_are_always_hard() -> None:
    level, _, reason = bt.difficulty(1.4, 450, technical=True)
    assert level == "hard"
    assert "iron rungs" in reason


def test_compare_flags_only_big_differences() -> None:
    assert bt.compare(2.0, 2.0, 15, 0.3) == (0, False)
    assert bt.compare(3.0, 2.0, 15, 0.3) == (50, True)
    # 25% off but only 0.1 mi: too small to matter.
    assert bt.compare(0.5, 0.4, 15, 0.3) == (25, False)
    assert bt.compare(1.0, None, 15, 0.3) == (None, False)


# ---------- fetch_usgs_elevation.py ----------


def test_metres_between_one_degree_of_latitude() -> None:
    assert usgs.metres_between([-119.0, 37.0], [-119.0, 38.0]) == pytest.approx(
        111_195, rel=1e-3
    )


def test_resample_spacing_and_both_ends() -> None:
    line = [[-119.0, 37.0], [-119.0, 37.001]]  # about 111 m due north
    points = usgs.resample(line, 30.0)
    distances = [p[0] for p in points]
    assert distances[:4] == [0.0, 30.0, 60.0, 90.0]
    assert distances[-1] == pytest.approx(111.2, abs=0.5)
    assert points[-1][1:] == (-119.0, 37.001)
    assert all(math.isclose(p[1], -119.0) for p in points)


@pytest.mark.parametrize(
    ("year", "memorial_friday", "columbus"),
    [(2026, "2026-05-22", "2026-10-12"), (2027, "2027-05-28", "2027-10-11")],
)
def test_holiday_peak_rules(year: int, memorial_friday: str, columbus: str) -> None:
    assert (
        bct.rule_date("friday_before_memorial_day", year).isoformat() == memorial_friday
    )
    assert bct.rule_date("columbus_day", year).isoformat() == columbus
    assert bct.rule_date("05-01", year).isoformat() == f"{year}-05-01"


def test_season_ok_months_combines_closures_and_nps_seasons() -> None:
    assert bt.season_ok_months({"closed_months": [12, 1, 2, 3]}) == [
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
    ]
    assert bt.season_ok_months({"nps_seasons": ["Spring", "Fall"]}) == [
        3,
        4,
        5,
        9,
        10,
        11,
    ]
    assert bt.months_text([12, 1, 3]) == "1;3;12"


def test_overlap_detection() -> None:
    line = [
        (-119.0, 37.0 + i * 0.0003) for i in range(20)
    ]  # ~33 m apart, heading north
    shifted = [(x + 0.0001, y) for x, y in line]  # ~9 m east: same path
    far = [(x + 0.01, y) for x, y in line]  # ~900 m east: different path
    found = bt.find_overlaps(
        {"a": line, "b": shifted, "c": far}, {"a": "p", "b": "p", "c": "p"}
    )
    assert found == {"a": ["b"], "b": ["a"], "c": []}
