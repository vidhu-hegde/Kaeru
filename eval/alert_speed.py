"""Alert speed: how fast do we tell the user, and how many do we miss, at each polling interval?

    python -m eval.alert_speed --intervals 1 5 15

We may not poll Recreation.gov on a schedule (ADR 006), so there is no real timeline of
cancellations. The timeline here is **synthetic**: cancellations appear at random times and stay open
for a random time (exponential, a mean we choose and print). Every result row says `synthetic`.
The numbers are about the polling schedule, not about real Recreation.gov behaviour.

Latency = the wait until the next poll + the Notifier's hand-off to the channel. Delivery to an inbox
is not included. Times are minutes.
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import statistics
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
SOURCE = "synthetic"


@dataclass(frozen=True)
class Cancellation:
    appears: float  # minutes from 0
    open_for: float  # minutes until someone else books it


@dataclass(frozen=True)
class Simulation:
    latencies: list[float]  # one per cancellation we found, in input order
    missed: int


@dataclass(frozen=True)
class Row:
    source: str
    mean_open_minutes: float
    interval_minutes: float
    total: int
    found: int
    missed: int
    missed_share: float
    median_latency: float | None
    p90_latency: float | None
    requests_per_hour: float
    campground_months: (
        int  # what requests_per_hour counts: one request per campground-month
    )


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile: the smallest value with at least pct% of the values at or below."""
    if not values:
        raise ValueError("no values")
    ranked = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ranked)))
    return ranked[rank - 1]


def simulate(timeline: list[Cancellation], interval: float) -> Simulation:
    """Polls happen at 0, interval, 2*interval, ... A cancellation is found at the first poll at or
    after it appears, if it is still open then (a poll at the very moment it closes is too late)."""
    latencies: list[float] = []
    missed = 0
    for c in timeline:
        poll = math.ceil(c.appears / interval - 1e-9) * interval
        if poll < c.appears + c.open_for - 1e-9:
            latencies.append(poll - c.appears)
        else:
            missed += 1
    return Simulation(latencies, missed)


def summarize(
    result: Simulation,
    interval: float,
    campground_months: int,
    mean_open_minutes: float = 0.0,
    source: str = SOURCE,
) -> Row:
    found, missed = len(result.latencies), result.missed
    total = found + missed
    return Row(
        source=source,
        mean_open_minutes=mean_open_minutes,
        interval_minutes=interval,
        total=total,
        found=found,
        missed=missed,
        missed_share=missed / total if total else 0.0,
        median_latency=statistics.median(result.latencies) if found else None,
        p90_latency=percentile(result.latencies, 90) if found else None,
        requests_per_hour=60 / interval * campground_months,
        campground_months=campground_months,
    )


def synthetic_timeline(count: int, mean_open: float, seed: int) -> list[Cancellation]:
    rng = random.Random(seed)
    return [
        Cancellation(rng.uniform(0, 24 * 60), rng.expovariate(1 / mean_open))
        for _ in range(count)
    ]


def measure_handoff_ms(count: int = 200) -> float:
    """Median time the real Notifier takes to hand an alert to a (fake, instant) email channel."""
    from notifier.sent_log import InMemorySentLog
    from notifier.service import Notifier
    from schemas import Contact, Opening, Provenance, Watch

    now = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)
    prov = Provenance(source="alert speed test", fetched_at=now)
    contact = Contact(
        contact_id="c", user_id="u", role="self", name="Speed", email="s@example.com",
        provenance=prov,
    )  # fmt: skip
    watch = Watch(
        watch_id="w", nickname="speed", campground_ids=(232447,),
        start_date=date(2026, 12, 1), end_date=date(2026, 12, 8), min_nights=2,
        contact_ref="c", provenance=prov,
    )  # fmt: skip

    class Directory:
        def lookup(self, ref: str) -> Contact | None:
            return contact

    class Instant:
        name = "email"

        def send(self, to: str, text: str, subject: str | None = None) -> str:
            return "ok"

    notifier = Notifier(Directory(), {"email": Instant()}, InMemorySentLog())
    spent: list[float] = []
    for i in range(count):
        opening = Opening(
            opening_id=f"w|{i}|2026-12-03|2026-12-05|1", watch_id="w", campground_id=232447,
            campsite_id=str(i + 1), site_name=str(i + 1), loop="Upper Pines",
            site_type="STANDARD NONELECTRIC", start_date=date(2026, 12, 3),
            end_date=date(2026, 12, 5), nights=2, first_seen_at=now + timedelta(seconds=i),
            provenance=prov,
        )  # fmt: skip
        start = time.perf_counter()
        notifier.notify_opening(opening, watch, now)
        spent.append((time.perf_counter() - start) * 1000)
    return statistics.median(spent)


def run(
    intervals: list[float],
    means: list[float],
    count: int,
    seed: int,
    campground_months: int,
) -> list[Row]:
    rows = []
    for mean in means:
        timeline = synthetic_timeline(count, mean, seed)
        for interval in intervals:
            rows.append(
                summarize(
                    simulate(timeline, interval), interval, campground_months, mean
                )
            )
    return rows


def write_results(
    rows: list[Row], handoff_ms: float, count: int, seed: int
) -> tuple[Path, Path]:
    RESULTS.mkdir(parents=True, exist_ok=True)
    csv_path, md_path = RESULTS / "alert_speed.csv", RESULTS / "alert_speed.md"
    fields = list(Row.__dataclass_fields__)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: getattr(row, k) for k in fields})

    def num(value: float | None) -> str:
        return "none found" if value is None else f"{value:.1f}"

    about = (
        f"Source of every row: **{SOURCE}**. {count} made-up cancellations per row (seed {seed}), "
        "appearing at random times over a day and staying open for a random time (exponential, "
        "the mean is in the first column). We may not poll Recreation.gov on a schedule (ADR 006), "
        "so these numbers are about the polling schedule, not about real Recreation.gov behaviour."
    )
    latency = (
        "Latency is minutes from the cancellation to the alert being handed to the channel: the "
        f"wait for the next poll plus the Notifier hand-off (median {handoff_ms:.2f} ms with an "
        "instant fake channel). Delivery to an inbox is not included."
    )
    months = rows[0].campground_months if rows else 1
    unit = "per campground-month" if months == 1 else f"for {months} campground-months"
    header = (
        "| Mean open (min) | Poll every (min) | Cancellations | Found | Missed | Missed share "
        f"| Median latency (min) | p90 latency (min) | Requests per hour ({unit}) |"
    )
    requests_note = (
        "Each poll makes one request per campground per month of the watch's dates, so a watch on "
        "several campgrounds or months multiplies the last column (the Recreation.gov rate limit "
        "depends on this). This run counts "
        f"{months} campground-month{'' if months == 1 else 's'} per poll (`--campground-months`)."
    )
    lines = [
        "# Alert speed",
        "",
        about,
        "",
        latency,
        "",
        header,
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r.mean_open_minutes:g} | {r.interval_minutes:g} | {r.total} | {r.found} "
            f"| {r.missed} | {r.missed_share:.0%} | {num(r.median_latency)} "
            f"| {num(r.p90_latency)} | {r.requests_per_hour:g} |"
        )
    lines += ["", requests_note]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return csv_path, md_path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m eval.alert_speed")
    p.add_argument("--intervals", nargs="+", type=float, default=[1, 5, 15])
    p.add_argument("--mean-open", nargs="+", type=float, default=[3, 8, 30])
    p.add_argument("--count", type=int, default=1000)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--campground-months", type=int, default=1)
    args = p.parse_args(argv)
    if min(args.intervals) <= 0 or min(args.mean_open) <= 0:
        p.error("intervals and mean open times must be more than 0")
    rows = run(
        args.intervals, args.mean_open, args.count, args.seed, args.campground_months
    )
    csv_path, md_path = write_results(rows, measure_handoff_ms(), args.count, args.seed)
    print(md_path.read_text(encoding="utf-8"))
    print(f"Wrote {csv_path} and {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
