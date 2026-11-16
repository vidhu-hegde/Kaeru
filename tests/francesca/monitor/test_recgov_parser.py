"""Parsing the Recreation.gov month answer. Fixtures are real answers (saved 2026-11-13),
trimmed to a few sites each."""

import json
from datetime import date
from pathlib import Path

import pytest

from monitor.errors import SourceError
from monitor.recgov_parser import UnexpectedFormat, parse_month

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "recgov"
NOV = date(2026, 11, 1)


def load(campground_id: int) -> bytes:
    return (FIXTURES / f"{campground_id}_2026-11.json").read_bytes()


def test_upper_pines_has_open_sites_with_available_nights():
    month = parse_month(load(232447), 232447, NOV)
    assert month.campground_id == 232447 and month.month == NOV
    assert len(month.sites) == 6
    assert month.has_data
    available = {
        s.site: s.available_nights() for s in month.sites if s.available_nights()
    }
    assert available, "the saved Upper Pines answer has sites with free nights"
    some_site = next(iter(available))
    assert all(isinstance(n, date) and n.month == 11 for n in available[some_site])


def test_every_night_status_is_one_of_the_known_values():
    month = parse_month(load(232447), 232447, NOV)
    seen = {st for s in month.sites for st in s.nights.values()}
    assert seen <= {
        "available",
        "reserved",
        "closed",
        "not_reservable",
        "not_available",
    }
    assert "unknown" not in seen


def test_site_details_come_through():
    site = parse_month(load(232447), 232447, NOV).sites[0]
    assert site.campsite_id.isdigit() and site.site
    assert site.loop == "Upper Pines"
    assert site.site_type in {
        "STANDARD NONELECTRIC",
        "RV NONELECTRIC",
        "TENT ONLY NONELECTRIC",
    }
    assert len(site.nights) in (28, 29, 30)


@pytest.mark.parametrize("campground_id", [232449, 232508])
def test_closed_campground_has_sites_but_no_data_and_is_never_available(campground_id):
    month = parse_month(load(campground_id), campground_id, NOV)
    assert len(month.sites) == 6
    assert not month.has_data
    assert all(s.nights == {} and s.available_nights() == [] for s in month.sites)


def test_seawall_not_available_is_not_available():
    month = parse_month(load(234674), 234674, NOV)
    statuses = {st for s in month.sites for st in s.nights.values()}
    assert statuses == {"not_available"}
    assert all(s.available_nights() == [] for s in month.sites)


def test_an_unseen_status_becomes_unknown_and_is_never_available():
    data = json.loads(load(232447))
    site = next(iter(data["campsites"].values()))
    first_night = next(iter(site["availabilities"]))
    site["availabilities"][first_night] = "Something New"
    parsed = parse_month(json.dumps(data).encode(), 232447, NOV)
    changed = next(s for s in parsed.sites if s.campsite_id == site["campsite_id"])
    assert changed.nights[date.fromisoformat(first_night[:10])] == "unknown"
    assert date.fromisoformat(first_night[:10]) not in changed.available_nights()


def test_a_site_without_availabilities_has_no_nights():
    data = json.loads(load(232447))
    site = next(iter(data["campsites"].values()))
    del site["availabilities"]
    parsed = parse_month(json.dumps(data).encode(), 232447, NOV)
    assert (
        next(s for s in parsed.sites if s.campsite_id == site["campsite_id"]).nights
        == {}
    )


@pytest.mark.parametrize(
    "body",
    [
        b"<html>blocked</html>",
        b"[1, 2]",
        b'{"campsites": []}',
        b"{}",
        b'{"campsites": 5}',
    ],
)
def test_an_unexpected_answer_is_an_error_not_an_empty_month(body):
    with pytest.raises(UnexpectedFormat) as caught:
        parse_month(body, 232447, NOV)
    assert isinstance(caught.value, SourceError)


def test_a_night_outside_the_requested_month_is_kept_as_it_is():
    """We do not drop or move nights: the answer can include the next month's first days."""
    data = json.loads(load(232447))
    site = next(iter(data["campsites"].values()))
    site["availabilities"]["2026-12-01T00:00:00Z"] = "Available"
    parsed = parse_month(json.dumps(data).encode(), 232447, NOV)
    assert (
        date(2026, 12, 1)
        in next(
            s for s in parsed.sites if s.campsite_id == site["campsite_id"]
        ).available_nights()
    )
