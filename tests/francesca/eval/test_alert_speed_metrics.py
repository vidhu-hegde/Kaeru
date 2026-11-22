"""The alert speed metrics, on a tiny hand-made timeline whose answers are known by hand.

Times are minutes from 0. A poller asks at 0, I, 2I, ... A cancellation that appears at `t` and stays
open `d` minutes is found at the first poll p with t <= p < t + d, and missed when there is none.
"""

from __future__ import annotations

import pytest

from eval.alert_speed import Cancellation, percentile, simulate, summarize

TIMELINE = [
    Cancellation(appears=1.0, open_for=10.0),  # A
    Cancellation(
        appears=6.0, open_for=2.0
    ),  # B: gone before the next poll at 5-minute spacing
    Cancellation(appears=10.0, open_for=100.0),  # C: appears exactly on a poll
]


def test_every_minute_finds_everything_at_once() -> None:
    result = simulate(TIMELINE, interval=1.0)
    assert result.latencies == [0.0, 0.0, 0.0] and result.missed == 0


def test_every_five_minutes_finds_two_and_misses_the_short_one() -> None:
    result = simulate(TIMELINE, interval=5.0)
    assert result.latencies == [4.0, 0.0]  # A at 5, C at 10
    assert result.missed == 1  # B: next poll at 10, but it closed at 8


def test_every_fifteen_minutes_misses_two_of_three() -> None:
    result = simulate(TIMELINE, interval=15.0)
    assert result.latencies == [5.0]  # only C, found at 15
    assert result.missed == 2


def test_a_cancellation_that_closes_exactly_on_a_poll_is_missed() -> None:
    result = simulate([Cancellation(appears=1.0, open_for=4.0)], interval=5.0)
    assert (
        result.missed == 1 and result.latencies == []
    )  # closes at 5.0, the poll at 5.0


def test_summary_numbers() -> None:
    row = summarize(simulate(TIMELINE, interval=5.0), interval=5.0, campground_months=1)
    assert row.found == 2 and row.missed == 1 and row.total == 3
    assert row.missed_share == pytest.approx(1 / 3)
    assert row.median_latency == 2.0 and row.p90_latency == 4.0
    assert row.requests_per_hour == 12.0  # 60 / 5, one campground-month per poll


def test_requests_per_hour_grow_with_the_campgrounds_asked() -> None:
    row = summarize(
        simulate(TIMELINE, interval=15.0), interval=15.0, campground_months=3
    )
    assert row.requests_per_hour == 12.0  # 4 polls an hour x 3


def test_nothing_found_has_no_latency_numbers_not_zero() -> None:
    row = summarize(
        simulate([Cancellation(1.0, 1.0)], interval=15.0),
        interval=15.0,
        campground_months=1,
    )
    assert row.median_latency is None and row.p90_latency is None and row.missed == 1


def test_percentile_uses_the_nearest_rank() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    assert percentile(values, 50) == 5.0
    assert percentile(values, 90) == 9.0
    assert percentile([4.0], 90) == 4.0
    with pytest.raises(ValueError):
        percentile([], 50)


def test_the_command_writes_a_labelled_csv_and_table(tmp_path, monkeypatch) -> None:
    from eval import alert_speed

    monkeypatch.setattr(alert_speed, "RESULTS", tmp_path)
    assert (
        alert_speed.main(["--intervals", "5", "--mean-open", "8", "--count", "50"]) == 0
    )
    csv_text = (tmp_path / "alert_speed.csv").read_text(encoding="utf-8")
    md_text = (tmp_path / "alert_speed.md").read_text(encoding="utf-8")
    assert csv_text.splitlines()[0].startswith("source,")
    assert all(line.startswith("synthetic,") for line in csv_text.splitlines()[1:])
    assert "synthetic" in md_text and "not about real Recreation.gov" in md_text


def test_the_requests_column_says_what_it_counts(tmp_path, monkeypatch) -> None:
    """Reviews on #101: one campground-month per poll is an assumption, so the table must say so."""
    from eval import alert_speed

    monkeypatch.setattr(alert_speed, "RESULTS", tmp_path)
    args = ["--intervals", "5", "--mean-open", "8", "--count", "50"]
    assert alert_speed.main(args) == 0
    md = (tmp_path / "alert_speed.md").read_text(encoding="utf-8")
    assert "Requests per hour (per campground-month)" in md
    assert (
        "one request per campground per month" in md
    )  # how a bigger watch multiplies it
    csv_text = (tmp_path / "alert_speed.csv").read_text(encoding="utf-8").splitlines()
    assert "campground_months" in csv_text[0].split(",")

    assert alert_speed.main([*args, "--campground-months", "3"]) == 0
    md = (tmp_path / "alert_speed.md").read_text(encoding="utf-8")
    assert "Requests per hour (for 3 campground-months)" in md
    assert "per campground-month)" not in md
