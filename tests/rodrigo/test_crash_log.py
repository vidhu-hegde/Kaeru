"""An agent crash is shown to the user as "Something went wrong", so the server log must say
which agent broke and why (otherwise a live-site failure can't be found)."""

from __future__ import annotations

import logging
import urllib.error
from datetime import UTC, datetime

import pytest

from orchestrator import Orchestrator, fakes, make_stub_agents
from tools import weather


class BrokenPlanner:
    def plan(self, request):
        raise KeyError("boom")


def test_a_planner_crash_is_written_to_the_server_log(caplog):
    orch = Orchestrator(
        make_stub_agents(planner=BrokenPlanner()), clock=lambda: fakes.NOW
    )
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hello")
    orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    with caplog.at_level(logging.WARNING, logger="kaeru.graph"):
        trip = orch.confirm("t-1", list(fakes.ALL_FIELDS))
    assert trip.escalation is not None
    crash = [r for r in caplog.records if r.name == "kaeru.graph"]
    assert crash and crash[0].exc_info and "KeyError" in crash[0].getMessage()


@pytest.mark.parametrize(
    "error",
    [ConnectionResetError("reset"), urllib.error.URLError("down"), TimeoutError()],
)
def test_a_dropped_nws_connection_means_weather_unavailable(monkeypatch, error):
    def fail(*_a, **_k):
        raise error

    monkeypatch.setattr(weather.urllib.request, "urlopen", fail)
    with pytest.raises(weather.WeatherUnavailable):
        weather.NwsSource().forecast("yose", datetime(2026, 11, 23, tzinfo=UTC))
