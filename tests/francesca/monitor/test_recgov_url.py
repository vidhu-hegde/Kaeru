"""How we build the Recreation.gov availability request (offline; no network)."""

from datetime import date

import pytest

from monitor.recgov import availability_request, month_start


def test_month_start_is_the_first_of_the_month():
    assert month_start(date(2026, 11, 15)) == date(2026, 11, 1)
    assert month_start(date(2026, 12, 1)) == date(2026, 12, 1)


def test_request_for_upper_pines_in_november():
    url, params = availability_request(232447, date(2026, 11, 15))
    assert (
        url
        == "https://www.recreation.gov/api/camps/availability/campground/232447/month"
    )
    assert params == {"start_date": "2026-11-01T00:00:00.000Z"}


@pytest.mark.parametrize("campground_id", [232447, 232449, 232508, 234674])
def test_all_four_campgrounds_are_accepted(campground_id):
    url, _ = availability_request(campground_id, date(2027, 6, 1))
    assert f"/campground/{campground_id}/month" in url


def test_a_campground_we_do_not_cover_is_rejected():
    with pytest.raises(ValueError):
        availability_request(999, date(2026, 11, 1))
