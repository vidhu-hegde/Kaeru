"""Score the Safety Checker on the 40 test trips (proposal targets, Thu Nov 26 test).

Run from the repo root:

    python -m agents.safety.evaluate
    python -m agents.safety.evaluate --trails path/to/trails.csv   # before PR #7/#8 merge

Prints one line per trip and the two proposal numbers: share of unsafe trips caught
(target at least 90%) and share of safe trips wrongly blocked (target at most 10%).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from .checker import check_plan
from .plan import trip_from_json
from .trails import TRAILS_CSV, load_trails

ROOT = Path(__file__).resolve().parents[2]
TRIPS_JSON = ROOT / "eval" / "safety_trips" / "trips.json"

CAUGHT_TARGET = 0.90
WRONGLY_BLOCKED_TARGET = 0.10


@dataclass(frozen=True)
class TripScore:
    trip_id: str
    expected_status: str
    got_status: str
    expected_flags: tuple[str, ...]
    got_flags: tuple[str, ...]

    @property
    def status_right(self) -> bool:
        return self.expected_status == self.got_status

    @property
    def flags_right(self) -> bool:
        return self.expected_flags == self.got_flags


@dataclass(frozen=True)
class Summary:
    scores: tuple[TripScore, ...]

    def _of(self, status: str) -> list[TripScore]:
        return [s for s in self.scores if s.expected_status == status]

    @property
    def caught(self) -> float:
        unsafe = self._of("flag")
        return sum(s.got_status == "flag" for s in unsafe) / len(unsafe)

    @property
    def wrongly_blocked(self) -> float:
        safe = self._of("pass")
        return sum(s.got_status == "flag" for s in safe) / len(safe)

    @property
    def right_rule(self) -> float:
        """Share of trips where exactly the expected rules flagged (stricter than status)."""
        return sum(s.flags_right for s in self.scores) / len(self.scores)

    @property
    def meets_targets(self) -> bool:
        return (
            self.caught >= CAUGHT_TARGET
            and self.wrongly_blocked <= WRONGLY_BLOCKED_TARGET
        )


def run(trips_path: Path = TRIPS_JSON, trails_path: Path = TRAILS_CSV) -> Summary:
    trails = load_trails(trails_path)
    trips = json.loads(trips_path.read_text(encoding="utf-8"))["trips"]
    scores = []
    for raw in trips:
        trip = trip_from_json(raw)
        check = check_plan(
            trip.days, trip.conditions, trip.profile, trails, trip.checked_at
        )
        scores.append(
            TripScore(
                trip.id,
                trip.expected_status,
                check.status,
                trip.expected_flags,
                tuple(check.flags),
            )
        )
    return Summary(tuple(scores))


def report(summary: Summary) -> str:
    lines = [f"{'trip':<5} {'expected':<8} {'got':<5} result  rules"]
    for s in summary.scores:
        mark = "ok" if s.status_right and s.flags_right else "WRONG"
        rules = ", ".join(s.got_flags) or "-"
        if not s.flags_right:
            rules += f"   (expected: {', '.join(s.expected_flags) or '-'})"
        lines.append(
            f"{s.trip_id:<5} {s.expected_status:<8} {s.got_status:<5} {mark:<7} {rules}"
        )
    lines += [
        "",
        f"Unsafe trips caught:        {summary.caught:.0%}  (target at least {CAUGHT_TARGET:.0%})",
        (
            f"Safe trips wrongly blocked: {summary.wrongly_blocked:.0%}  "
            f"(target at most {WRONGLY_BLOCKED_TARGET:.0%})"
        ),
        f"Exactly the right rules:    {summary.right_rule:.0%}",
        f"Meets proposal targets:     {'yes' if summary.meets_targets else 'NO'}",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trips", type=Path, default=TRIPS_JSON)
    parser.add_argument("--trails", type=Path, default=TRAILS_CSV)
    args = parser.parse_args()
    print(report(run(args.trips, args.trails)))


if __name__ == "__main__":
    main()
