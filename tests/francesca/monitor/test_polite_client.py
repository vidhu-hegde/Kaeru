"""The polite HTTP client: rate limit, backoff with jitter, Retry-After, blocked handling.

All offline: a fake clock (sleeping costs no real time) and a scripted fake HTTP client.
"""

import itertools
import random
import re

import pytest
from monitor_fakes import make, network_error, response

from monitor.errors import AvailabilityBlocked, SourceError, SourceUnavailable
from monitor.polite import GENERIC_USER_AGENT, PoliteClient

URL = "https://example.test/api"


def gaps(http):
    times = [c[0] for c in http.calls]
    return [b - a for a, b in itertools.pairwise(times)]


# ---- rate limit ------------------------------------------------------------


def test_two_requests_in_a_row_are_spaced_by_the_minimum_interval():
    client, http, _ = make([response(), response()], min_interval=2.0)
    client.get(URL)
    client.get(URL)
    assert gaps(http)[0] >= 2.0


def test_no_extra_wait_when_enough_time_has_passed():
    client, _http, clock = make([response(), response()], min_interval=2.0)
    client.get(URL)
    clock.advance(10)
    before = clock.monotonic()
    client.get(URL)
    assert clock.monotonic() == before  # did not sleep


def test_min_interval_cannot_be_set_below_one_second():
    with pytest.raises(ValueError):
        make([], min_interval=0.1)


# ---- success ----------------------------------------------------------------


def test_success_returns_the_response_with_its_headers():
    client, _, _ = make([response(200, b'{"a": 1}', X_RateLimit_Remaining="9")])
    r = client.get(URL)
    assert r.json() == {"a": 1}
    assert r.headers["x-ratelimit-remaining"] == "9"
    assert client.request_count == 1


# ---- backoff with jitter -----------------------------------------------------


def test_backoff_grows_and_has_jitter():
    client, http, _ = make(
        [response(429), response(429), response(429), response(200)],
        min_interval=1.0,
        base_delay=2.0,
        max_retries=3,
    )
    client.get(URL)
    waits = gaps(http)
    for n, wait in enumerate(waits):
        backoff = 2.0 * 2**n
        assert backoff <= wait <= backoff * 1.5 + 1e-9, (n, wait)
    assert waits[0] < waits[1] < waits[2]


def test_jitter_differs_between_clients():
    waits = []
    for seed in (1, 2):
        client, http, _clock = make(
            [response(429), response(200)], base_delay=2.0, min_interval=1.0
        )
        client._rng = random.Random(seed)
        client.get(URL)
        waits.append(gaps(http)[0])
    assert waits[0] != waits[1]


def test_five_hundred_is_retried_then_succeeds():
    client, http, _ = make([response(503), response(200)])
    assert client.get(URL).status == 200
    assert len(http.calls) == 2


def test_network_error_is_retried():
    client, http, _ = make([network_error(), response(200)])
    assert client.get(URL).status == 200
    assert len(http.calls) == 2


def test_server_errors_every_time_raise_source_unavailable():
    client, http, _ = make([response(500)] * 4, max_retries=3)
    with pytest.raises(SourceUnavailable):
        client.get(URL)
    assert len(http.calls) == 4  # first try + 3 retries


# ---- Retry-After ---------------------------------------------------------------


def test_retry_after_seconds_is_honoured():
    client, http, _ = make([response(429, Retry_After="30"), response(200)])
    client.get(URL)
    assert gaps(http)[0] >= 30


def test_retry_after_http_date_is_honoured():
    # the fake clock starts at 2026-11-13 12:00:00 UTC; 45 seconds later:
    client, http, _ = make(
        [response(429, Retry_After="Fri, 13 Nov 2026 12:00:45 GMT"), response(200)]
    )
    client.get(URL)
    assert gaps(http)[0] >= 45


def test_a_very_long_retry_after_pauses_instead_of_sleeping():
    client, http, clock = make([response(429, Retry_After="3600")], max_retry_after=300)
    before = clock.monotonic()
    with pytest.raises(AvailabilityBlocked) as caught:
        client.get(URL)
    assert caught.value.retry_after_seconds == 3600
    assert clock.monotonic() == before  # never slept an hour
    assert len(http.calls) == 1


# ---- blocked ----------------------------------------------------------------------


def test_repeated_429_ends_in_availability_blocked():
    client, http, _ = make([response(429)] * 4, max_retries=3)
    with pytest.raises(AvailabilityBlocked):
        client.get(URL)
    assert len(http.calls) == 4


def test_403_is_blocked_at_once_without_retrying():
    client, http, _ = make([response(403)])
    with pytest.raises(AvailabilityBlocked):
        client.get(URL)
    assert len(http.calls) == 1


def test_other_client_errors_are_not_retried():
    client, http, _ = make([response(404)])
    with pytest.raises(SourceError) as caught:
        client.get(URL)
    assert not isinstance(caught.value, AvailabilityBlocked)
    assert len(http.calls) == 1


# ---- identity ----------------------------------------------------------------------


def test_user_agent_is_generic_and_always_sent():
    client, http, _ = make([response()])
    client.get(URL, headers={"User-Agent": "someone@example.com"})
    sent = http.calls[0][3]["User-Agent"]
    assert sent == GENERIC_USER_AGENT
    assert "@" not in sent and re.fullmatch(r"[\w./ ();,-]+", sent)
    assert "francesca" not in sent.lower() and "itba" not in sent.lower()


def test_client_type_is_the_polite_one():
    client, _, _ = make([])
    assert isinstance(client, PoliteClient)


def test_default_spacing_is_the_ten_second_crawl_delay():
    """robots.txt on recreation.gov asks for 10 s between requests (ADR 006)."""
    client, http, _ = make([response(), response()])  # no min_interval given
    client.get(URL)
    client.get(URL)
    assert gaps(http)[0] >= 10.0
