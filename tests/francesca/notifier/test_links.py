"""Booking links are built by code from IDs (CLAUDE.md), never written by an LLM."""

import pytest

from notifier.links import booking_link, campground_link


def test_the_exact_site_link_is_built_from_the_campsite_id() -> None:
    assert (
        booking_link("100", 232447)
        == "https://www.recreation.gov/camping/campsites/100"
    )


def test_a_missing_campsite_id_falls_back_to_the_campground_page() -> None:
    assert (
        booking_link("", 232447)
        == "https://www.recreation.gov/camping/campgrounds/232447"
    )
    assert campground_link(232449).endswith("/camping/campgrounds/232449")


@pytest.mark.parametrize("bad", ["../x", "10 0", "100?x=1", "a/b", "100#frag", "<b>"])
def test_an_odd_campsite_id_never_ends_up_in_the_link(bad: str) -> None:
    assert booking_link(bad, 232447) == campground_link(232447)
