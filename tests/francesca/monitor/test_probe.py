"""The probe asks each campground for one month, saves the raw answer, and describes it."""

import json
from datetime import date

import pytest
from monitor_fakes import make, response

from monitor.errors import AvailabilityBlocked
from monitor.probe import RATE_LIMIT_HEADER_HINTS, probe_campgrounds, summarize

SAMPLE = {
    "campsites": {
        "88": {
            "campsite_id": "88",
            "site": "031",
            "availabilities": {
                "2026-11-01T00:00:00Z": "Reserved",
                "2026-11-02T00:00:00Z": "Available",
                "2026-11-03T00:00:00Z": "Available",
            },
        },
        "89": {
            "campsite_id": "89",
            "site": "032",
            "availabilities": {"2026-11-01T00:00:00Z": "Not Available"},
        },
    },
    "count": 2,
}


def test_summary_counts_sites_and_each_status_value():
    s = summarize(json.dumps(SAMPLE).encode())
    assert s["top_level_keys"] == ["campsites", "count"]
    assert s["campsites"] == 2
    assert s["status_values"] == {"Available": 2, "Not Available": 1, "Reserved": 1}
    assert s["first_night"] == "2026-11-01T00:00:00Z"
    assert s["last_night"] == "2026-11-03T00:00:00Z"


def test_summary_does_not_crash_on_an_unexpected_answer():
    assert summarize(b"<html>blocked</html>")["json"] is False
    assert summarize(b"[1, 2]")["top_level_keys"] == []
    assert summarize(b"{}")["campsites"] == 0


def test_probe_saves_one_raw_file_per_campground(tmp_path):
    body = json.dumps(SAMPLE).encode()
    client, http, _ = make([response(200, body)] * 4)
    results = probe_campgrounds(client, date(2026, 11, 13), tmp_path)
    assert [r.campground_id for r in results] == [232447, 232449, 232508, 234674]
    assert all(r.status == 200 for r in results)
    for r in results:
        assert r.saved_path.read_bytes() == body
        assert r.saved_path.parent == tmp_path
    assert len(http.calls) == 4
    assert [c[2]["start_date"] for c in http.calls] == ["2026-11-01T00:00:00.000Z"] * 4


def test_probe_notes_rate_limit_headers(tmp_path):
    client, _, _ = make(
        [
            response(
                200,
                b"{}",
                X_RateLimit_Remaining="59",
                Cache_Control="max-age=60",
                Server="x",
            )
        ]
        + [response(200, b"{}")] * 3
    )
    first = probe_campgrounds(client, date(2026, 11, 13), tmp_path)[0]
    assert first.headers_of_interest["x-ratelimit-remaining"] == "59"
    assert first.headers_of_interest["cache-control"] == "max-age=60"
    assert "server" not in first.headers_of_interest
    assert "retry-after" in RATE_LIMIT_HEADER_HINTS


def test_probe_stops_and_reports_when_blocked(tmp_path):
    client, http, _ = make([response(403)])
    with pytest.raises(AvailabilityBlocked):
        probe_campgrounds(client, date(2026, 11, 13), tmp_path)
    assert len(http.calls) == 1  # did not go on to the other campgrounds


# ---- robots.txt: /api is disallowed for automated clients (ADR 006) ---------------


def test_live_run_is_refused_without_the_explicit_flag(monkeypatch, capsys):
    from monitor import probe

    def no_network(*args, **kwargs):  # would mean we tried to go online
        raise AssertionError("network used")

    monkeypatch.setattr(probe, "HttpxClient", no_network)
    with pytest.raises(SystemExit) as caught:
        probe.main(["--once"])
    assert caught.value.code == 2
    assert "robots.txt" in capsys.readouterr().err


def test_default_spacing_follows_the_crawl_delay():
    from monitor.probe import CRAWL_DELAY_SECONDS

    assert CRAWL_DELAY_SECONDS == 10


def test_raw_probe_answers_cannot_be_committed_by_accident():
    from pathlib import Path

    gitignore = (Path(__file__).resolve().parents[3] / ".gitignore").read_text()
    assert "data/snapshots/probe/" in gitignore.splitlines()


def test_code_points_to_the_real_adr_file():
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    for module in ("monitor/recgov.py", "monitor/probe.py", "monitor/recgov_parser.py"):
        text = (root / module).read_text()
        for name in __import__("re").findall(r"docs/decisions/[\w.-]+\.md", text):
            assert (root / name).exists(), f"{module} mentions missing {name}"
