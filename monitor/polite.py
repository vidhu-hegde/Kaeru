"""A polite HTTP client: we are guests on Recreation.gov (CLAUDE.md: back off, pause, tell the user).

- never sends two requests closer than `min_interval` seconds;
- retries 429, 5xx and network errors with exponential backoff plus jitter;
- honours `Retry-After`; if it asks for more than `max_retry_after` seconds we stop instead
  of sleeping that long (the watch is paused and the user is told);
- 403 means we are blocked: stop at once, no retry;
- always sends the same generic User-Agent (no names, no emails).
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from .clock import Clock
from .errors import AvailabilityBlocked, NetworkError, SourceError, SourceUnavailable
from .http import HttpClient, HttpResponse

GENERIC_USER_AGENT = (
    "TripCopilot-Monitor/0.1 (university course project; polite polling)"
)
CRAWL_DELAY_SECONDS = 10.0  # robots.txt on recreation.gov: "Crawl-delay: 10" (ADR 006)
MIN_ALLOWED_INTERVAL = 1.0  # we never go faster than one request per second


class PoliteClient:
    def __init__(
        self,
        http: HttpClient,
        clock: Clock,
        *,
        rng: random.Random | None = None,
        min_interval: float = CRAWL_DELAY_SECONDS,
        max_retries: int = 3,
        base_delay: float = 2.0,
        max_retry_after: float = 300.0,
    ) -> None:
        if min_interval < MIN_ALLOWED_INTERVAL:
            raise ValueError(f"min_interval must be at least {MIN_ALLOWED_INTERVAL} s")
        self._http = http
        self._clock = clock
        self._rng = rng or random.Random()
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._base_delay = base_delay
        self._max_retry_after = max_retry_after
        self._last_request_at: float | None = None
        self.request_count = 0

    @property
    def clock(self) -> Clock:
        return self._clock

    def get(
        self,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        sent_headers = {**(headers or {}), "User-Agent": GENERIC_USER_AGENT}
        for attempt in range(self._max_retries + 1):
            self._wait_for_slot()
            retry_after: float | None = None
            try:
                response = self._send(url, params, sent_headers)
            except NetworkError as err:
                failure: SourceError = SourceUnavailable(str(err))
            else:
                if 200 <= response.status < 300:
                    return response
                if response.status == 403:
                    raise AvailabilityBlocked("403 Forbidden: we are blocked")
                if response.status == 429:
                    retry_after = self._retry_after(response)
                    if retry_after is not None and retry_after > self._max_retry_after:
                        raise AvailabilityBlocked(
                            f"asked to wait {retry_after:.0f} s: pausing",
                            retry_after_seconds=retry_after,
                        )
                    failure = AvailabilityBlocked(
                        "429 Too Many Requests", retry_after_seconds=retry_after
                    )
                elif response.status >= 500:
                    failure = SourceUnavailable(f"server error {response.status}")
                else:
                    raise SourceError(f"unexpected answer {response.status} for {url}")
            if attempt == self._max_retries:
                raise failure
            self._clock.sleep(self._delay(attempt, retry_after))
        raise AssertionError("unreachable")  # pragma: no cover

    # ---- helpers ---------------------------------------------------------------
    def _send(self, url, params, headers) -> HttpResponse:
        self.request_count += 1
        self._last_request_at = self._clock.monotonic()
        return self._http.get(url, params=params, headers=headers)

    def _wait_for_slot(self) -> None:
        if self._last_request_at is None:
            return
        since = self._clock.monotonic() - self._last_request_at
        if since < self._min_interval:
            self._clock.sleep(self._min_interval - since)

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        backoff = self._base_delay * 2**attempt
        delay = max(backoff, retry_after or 0.0)
        return delay + self._rng.uniform(0, 0.5 * delay)  # jitter: spreads out retries

    def _retry_after(self, response: HttpResponse) -> float | None:
        value = response.headers.get("retry-after")
        if value is None:
            return None
        try:
            return max(0.0, float(value))
        except ValueError:
            pass
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)  # noqa: UP017
        now: datetime = self._clock.now()
        return max(0.0, (when - now).total_seconds())
