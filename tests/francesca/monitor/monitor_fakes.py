"""Test doubles for the monitor tests: a scripted HTTP client and helpers."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timezone

from monitor.clock import FakeClock
from monitor.errors import NetworkError
from monitor.http import HttpResponse

START = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)  # noqa: UP017


def response(status: int = 200, body: bytes = b"{}", **headers: str) -> HttpResponse:
    return HttpResponse(
        status=status,
        headers={k.replace("_", "-").lower(): v for k, v in headers.items()},
        body=body,
    )


@dataclass
class FakeHttp:
    """Returns the scripted answers in order; records every call with the clock's time."""

    clock: FakeClock
    script: list[HttpResponse | Exception]
    calls: list[tuple[float, str, dict, dict]] = field(default_factory=list)

    def get(self, url: str, params: dict | None = None, headers: dict | None = None):
        self.calls.append((self.clock.monotonic(), url, params or {}, headers or {}))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def network_error() -> NetworkError:
    return NetworkError("connection reset")


def make(script, **options):
    """A PoliteClient on a fake clock and scripted HTTP. Returns (client, http, clock)."""
    from monitor.polite import PoliteClient

    clock = FakeClock(START)
    http = FakeHttp(clock, list(script))
    client = PoliteClient(http, clock, rng=random.Random(1), **options)
    return client, http, clock
