"""Conditions agent (Workstream 2): weather, daylight and closures for one park and day.

Implements the Orchestrator's `ConditionsAgent` port (orchestrator/agents.py). No LLM: every
value comes from code (tools/conditions.py), so there is nothing for a model to pick or explain.

    from agents.conditions import ConditionsAgent
    agent = ConditionsAgent()                       # live NWS + NPS alerts
    agent.get("yose", date(2026, 12, 3), now)       # -> schemas.Conditions

When a source is down, or its answer is older than `max_age`, `get` raises
`orchestrator.agents.DataUnavailable`, and the graph shows "data may be out of date" instead of
planning as if the data were fresh (CLAUDE.md).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from orchestrator.agents import DataUnavailable
from schemas.conditions import Conditions
from tools.closures import AlertSource, AlertsUnavailable, NpsAlertsApi
from tools.conditions import build_conditions
from tools.weather import Forecast, NwsSource, WeatherSource, WeatherUnavailable

MAX_AGE = timedelta(hours=6)  # NWS updates the forecast about every hour


class _CheckedWeather:
    """Wraps a weather source and refuses a forecast that is too old."""

    def __init__(self, source: WeatherSource, max_age: timedelta) -> None:
        self.source = source
        self.max_age = max_age

    def forecast(self, park_code: str, now: datetime) -> Forecast:
        fc = self.source.forecast(park_code, now)
        if now - fc.fetched_at > self.max_age:
            raise DataUnavailable(
                f"weather for {park_code} is from {fc.fetched_at.isoformat()}, "
                f"older than {self.max_age}"
            )
        return fc


class ConditionsAgent:
    def __init__(
        self,
        weather: WeatherSource | None = None,
        alerts: AlertSource | None = None,
        max_age: timedelta = MAX_AGE,
    ) -> None:
        self.weather = _CheckedWeather(weather or NwsSource(), max_age)
        self.alerts = alerts or NpsAlertsApi()

    def get(self, park_code: str, day: date, now: datetime) -> Conditions:
        try:
            return build_conditions(park_code, day, now, self.weather, self.alerts)
        except (WeatherUnavailable, AlertsUnavailable) as e:
            raise DataUnavailable(str(e)) from e


__all__ = ["ConditionsAgent"]
