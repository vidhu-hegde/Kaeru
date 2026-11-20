"""How good are the tools and trail data? The "Tools and trail data" row of the test sets (#40).

    python -m tools.evaluate        # prints the four checks
    eval.suites.tools_data()        # the same numbers in the results table

Four checks against answers we did not compute ourselves (targets agreed on #40):
1. Tobler: hiking speed matches Tobler's formula on known slopes (exact).
2. Sun: sunrise and sunset within 2 minutes of the US Naval Observatory (data/manual/usno_sun_times.json).
3. Hike times: within the NPS published range (+/-10%) for the trails NPS gives a time for
   (data/manual/nps_hike_times.json). Target: at least 20 of 24 (21 at the calibrated factor).
   NOT independent: HIKE_TRAIL_FACTOR (1.4) was calibrated on these same NPS times (#42), so this
   shows agreement with NPS, not accuracy on hikes we did not tune to.
4. Trail distances: every trail within 15% (or 0.3 mi) of the NPS distance, or marked `review` in
   trails.csv. Same two limits as scripts/build_trails.py, so a short trail a few hundred feet off
   (Bridalveil Fall: 0.41 vs 0.5 mi) is not a miss. This passes by design (it checks the build
   applied its own rule), so the result also says how many trails are marked review.

Offline: reads data/ only.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date

from . import real, sun, tobler
from .models import PARK_TIMEZONES
from .trail_data import ROOT, trails

USNO_FILE = ROOT / "data" / "manual" / "usno_sun_times.json"
NPS_TIMES_FILE = ROOT / "data" / "manual" / "nps_hike_times.json"
SUN_MINUTES = 2
NPS_MARGIN = 0.10
NPS_TARGET = 20
DISTANCE_PCT, DISTANCE_MI = 15, 0.3  # same limits as scripts/build_trails.py
# Exact Tobler speeds (km/h) from the formula 6 * exp(-3.5 * |slope + 0.05|).
TOBLER_KNOWN = {
    -0.05: 6.0,
    0.0: 6 * math.exp(-0.175),
    0.10: 6 * math.exp(-0.525),
    -0.15: 6 * math.exp(-0.35),
}


@dataclass(frozen=True)
class Check:
    name: str
    right: int
    total: int
    target: int  # how many must be right to pass
    misses: tuple[str, ...]
    note: str = ""  # what the number does and does not show (Vidhatri, #77)

    @property
    def passed(self) -> bool:
        return self.right >= self.target

    def text(self) -> str:
        out = f"{self.name} {self.right}/{self.total}"
        return f"{out} ({self.note})" if self.note else out


def _minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm[:5].split(":"))
    return h * 60 + m


def tobler_check() -> Check:
    misses = tuple(
        f"slope {s}: {tobler.speed_kmh(s):.3f} km/h, formula {k:.3f}"
        for s, k in TOBLER_KNOWN.items()
        if not math.isclose(tobler.speed_kmh(s), k, rel_tol=1e-9)
    )
    n = len(TOBLER_KNOWN)
    return Check("Tobler slopes", n - len(misses), n, n, misses)


def sun_check() -> Check:
    answers = json.loads(USNO_FILE.read_text(encoding="utf-8"))["answers"]
    misses = []
    for a in answers:
        park = a["park_code"]
        rise, sets = sun.sunrise_sunset(
            park, date.fromisoformat(a["date"]), PARK_TIMEZONES[park]
        )
        off = max(
            abs(rise.hour * 60 + rise.minute - _minutes(a["sunrise"])),
            abs(sets.hour * 60 + sets.minute - _minutes(a["sunset"])),
        )
        if off > SUN_MINUTES:
            misses.append(f"{park} {a['date']}: {off} min from USNO")
    return Check(
        "sun vs USNO",
        len(answers) - len(misses),
        len(answers),
        len(answers),
        tuple(misses),
    )


def nps_times_check() -> Check:
    ranges = json.loads(NPS_TIMES_FILE.read_text(encoding="utf-8"))["hours"]
    misses = []
    for trail_id, (lo, hi) in ranges.items():
        hours = (
            real.trail_only_minutes(trail_id) / 60
        )  # NPS times are trailhead to trailhead
        if not lo * (1 - NPS_MARGIN) <= hours <= hi * (1 + NPS_MARGIN):
            misses.append(f"{trail_id}: {hours:.1f} h, NPS {lo}-{hi} h")
    return Check(
        "hike times in NPS range",
        len(ranges) - len(misses),
        len(ranges),
        NPS_TARGET,
        tuple(misses),
        "calibrated on these NPS times",
    )


def distance_check() -> Check:
    rows = list(trails().values())
    misses = []
    for r in rows:
        if not r["nps_distance_miles"] or r["check"] == "review":
            continue
        ours, nps = float(r["distance_miles"]), float(r["nps_distance_miles"])
        pct = 100 * (ours - nps) / nps
        if abs(pct) > DISTANCE_PCT and abs(ours - nps) > DISTANCE_MI:
            misses.append(
                f"{r['trail_id']}: {pct:.0f}% ({ours - nps:+.2f} mi), not marked review"
            )
    in_review = sum(r["check"] == "review" for r in rows)
    return Check(
        "trail distances",
        len(rows) - len(misses),
        len(rows),
        len(rows),
        tuple(misses),
        f"{in_review} marked review",
    )


def run() -> tuple[Check, ...]:
    return (tobler_check(), sun_check(), nps_times_check(), distance_check())


if __name__ == "__main__":
    for c in run():
        print(f"{'PASS' if c.passed else 'FAIL'}  {c.text()} (need {c.target})")
        for m in c.misses:
            print(f"      {m}")
