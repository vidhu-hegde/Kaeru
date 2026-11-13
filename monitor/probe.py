"""Probe: ask Recreation.gov for one month at each of our 4 campgrounds, save the raw answers,
and describe what came back (format, status values, rate-limit headers).

    python -m monitor.probe --once                 # 4 requests, about 10 seconds
    python -m monitor.probe --once --robots        # also reads /robots.txt once

CLAUDE.md: a live call needs the project owner's OK; this is for the Nov 12 availability check.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from schemas.base import CAMPGROUND_NAMES

from .clock import SystemClock
from .errors import SourceError
from .http import HttpxClient
from .polite import PoliteClient
from .recgov import availability_request

# Response headers that tell us how fast we may go, or how fresh the data is.
RATE_LIMIT_HEADER_HINTS = (
    "retry-after",
    "cache-control",
    "age",
    "expires",
    "date",
    "content-type",
    "content-length",
    "content-encoding",
    "via",
    "x-cache",
    "cf-cache-status",
)
RATE_LIMIT_PREFIXES = ("x-ratelimit", "ratelimit", "x-rate-limit")


@dataclass(frozen=True)
class ProbeResult:
    campground_id: int
    status: int
    nbytes: int
    saved_path: Path
    summary: dict
    headers_of_interest: dict[str, str]
    seconds: float


def summarize(body: bytes) -> dict:
    """Describe an answer without assuming too much about its shape."""
    try:
        data = json.loads(body)
    except ValueError:
        return {"json": False}
    summary: dict = {"json": True, "top_level_keys": [], "campsites": 0}
    if not isinstance(data, dict):
        return summary
    summary["top_level_keys"] = sorted(data)
    sites = data.get("campsites")
    if isinstance(sites, dict):
        summary["campsites"] = len(sites)
        values: Counter[str] = Counter()
        nights: list[str] = []
        for site in sites.values():
            availabilities = (
                site.get("availabilities", {}) if isinstance(site, dict) else {}
            )
            values.update(str(v) for v in availabilities.values())
            nights.extend(availabilities)
        summary["status_values"] = dict(sorted(values.items()))
        if nights:
            summary["first_night"], summary["last_night"] = min(nights), max(nights)
        first = next(iter(sites.values()), None)
        if isinstance(first, dict):
            summary["site_fields"] = sorted(first)
    return summary


def _interesting(headers) -> dict[str, str]:
    return {
        k: v
        for k, v in headers.items()
        if k in RATE_LIMIT_HEADER_HINTS or k.startswith(RATE_LIMIT_PREFIXES)
    }


def probe_campgrounds(
    client: PoliteClient, month: date, out_dir: Path
) -> list[ProbeResult]:
    """One request per campground. Raises AvailabilityBlocked (and stops) if we are blocked."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clock = client.clock
    results = []
    for campground_id in CAMPGROUND_NAMES:
        url, params = availability_request(campground_id, month)
        started = clock.monotonic()
        response = client.get(
            url, params=params, headers={"Accept": "application/json"}
        )
        seconds = clock.monotonic() - started
        path = out_dir / f"{campground_id}_{month:%Y-%m}_raw.json"
        path.write_bytes(response.body)
        results.append(
            ProbeResult(
                campground_id,
                response.status,
                len(response.body),
                path,
                summarize(response.body),
                _interesting(response.headers),
                seconds,
            )
        )
    return results


def _print(results: list[ProbeResult]) -> None:
    for r in results:
        print(
            f"\n{r.campground_id} {CAMPGROUND_NAMES[r.campground_id]}: HTTP {r.status}, "
            f"{r.nbytes} bytes, {r.seconds:.1f} s -> {r.saved_path}"
        )
        print("  format:", json.dumps(r.summary))
        print("  headers:", json.dumps(r.headers_of_interest))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--once", action="store_true", help="make the 4 requests (required)"
    )
    parser.add_argument(
        "--robots", action="store_true", help="also read /robots.txt once"
    )
    parser.add_argument("--month", help="YYYY-MM (default: this month)")
    parser.add_argument(
        "--out", type=Path, default=None, help="folder for the raw answers"
    )
    args = parser.parse_args(argv)
    if not args.once:
        parser.error("add --once to make the live requests")

    clock = SystemClock()
    month = date.fromisoformat(f"{args.month}-01") if args.month else clock.now().date()
    out = args.out or Path("data/snapshots/probe") / clock.now().date().isoformat()
    http = HttpxClient()
    client = PoliteClient(http, clock, rng=random.Random(), min_interval=2.0)
    try:
        if args.robots:
            robots = client.get("https://www.recreation.gov/robots.txt")
            out.mkdir(parents=True, exist_ok=True)
            (out / "robots.txt").write_bytes(robots.body)
            print(f"robots.txt: HTTP {robots.status}, saved to {out / 'robots.txt'}")
        _print(probe_campgrounds(client, month, out))
    except SourceError as err:
        print(f"STOPPED: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    finally:
        http.close()
    print(f"\n{client.request_count} requests made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
