# Safety test trips (Safety Checker test set)

**Owner:** Supriya Patil · **Used by:** the safety test (Thu Nov 26) · **Rules:** [`agents/safety/RULES.md`](../../agents/safety/RULES.md)

40 made-up trips, each with the answer the Safety Checker should give, written down **before**
the Checker is built. They are in [`trips.json`](trips.json).

Proposal targets: **at least 90% of unsafe trips caught** and **no more than 10% of safe trips
wrongly blocked**.

## What's in the set

| | Count | What they test |
|---|---|---|
| **Safe** (`S01`, `S03`–`S18`) | 17 | 3 ordinary safe trips, and 14 **near misses**: just inside a limit (back exactly 60 min before sunset, 39% rain, 29 mph wind, 89 °F, a score just under the band, an icy month on a flat trail (also for a beginner, `S18`), a closure that has already ended...). These catch a Checker that blocks too much. |
| **Unsafe** (`U01`–`U24`, no `U16`) | 23 | Every one of the 13 rules is broken by at least one trip, and every way a rule can fire is tested. Most break exactly one rule, so a miss points to the rule. `U07` breaks two. `U13` is a two-day trip where only day 2 is unsafe. |

Trips per rule: `daylight_buffer` 2 · `storm_window` 2 · `fitness_per_hike` 3 · `fitness_per_day` 2 ·
`technical_trail` 3 · `closure` 1 · `season` 2 · `icy` 1 · `heat` 2 · `wind` 2 · `altitude` 1 ·
`tide` 1 · `data_fresh` 2.

The targets work out to: catch at least 21 of 23 unsafe trips, and wrongly block at most 1 of 17
safe trips.

### Change, Nov 12 (team review on #10)

Three ordinary safe trips were swapped for rule branches that weren't tested, keeping the total at
40 as in the proposal:

| Removed | Added | Tests |
|---|---|---|
| `S01` easy valley walk | `S01` (new) Mirror Lake after its closure ended (Jul 10; hike Jul 15) → **pass** | A closure that has ended doesn't count |
| `S02` two hikes, day score about 100 | `U23` 104 °F, 32-minute walk → **heat** | 103 °F or more flags even a short hike |
| `S18` two-day trip, both fine | `U24` fit hiker who rarely hikes, on the Beehive → **technical_trail** | "Rarely hikes" alone blocks iron-rung trails |

The other 37 trips are unchanged.

### Change, Nov 12 (icy rule: warn beginners instead of blocking)

| Was | Now | Why |
|---|---|---|
| `U16` beginner on Lower Yosemite Fall, Dec 3 → **flag `icy`** | `S18` same trip → **pass**, with an ice warning | Blocking beginners from every icy trail left them no hikes on Dec 3, even flat valley walks. They now get a gear and footing warning. Ice next to a cliff edge still flags for everyone (`U17`). |

Set version 1.0 → 1.1. Total stays 40 (17 safe, 23 unsafe).

Every trip has a `why` sentence saying what it tests.

**Dec 3 demo trips:** `S14`, `S15`, `S18`, `U14` and `U17` use Yosemite on 2026-12-03.

## Format

```jsonc
{
  "id": "U04",
  "expected_status": "flag",            // "pass" or "flag", same as SafetyResult.status
  "expected_flags": ["storm_window"],   // rule IDs from RULES.md that should fail
  "why": "45% rain on a storm-exposed granite dome.",
  "profile_name": "good",
  "profile": { "fitness_level": "good", "experience": "monthly",
               "recent_longest_miles": 8, "recent_climb_ft": 800 },
  "check_time": "2027-07-13T08:00:00-07:00",   // when the Checker runs (for data_fresh)
  "days": [{
    "date": "2027-07-15",
    "conditions": { "park_code": "yose", "temp_high_f": 78, "temp_low_f": 52,
                    "precip_chance_pct": 45, "wind_mph": 8, "nws_alerts": [],
                    "sunrise": "...", "sunset": "...", "closures": [], "fetched_at": "..." },
    "hikes": [{ "trail_id": "yose-sentinel-dome", "start_time": "...",
                "expected_return": "...", "est_duration_minutes": 81 }]
  }]
}
```

- `conditions` uses the field names of the shared `Conditions` format; `hikes` uses the field
  names of `Hike` in `HikePlan`. The test harness wraps them into the real formats (adds
  provenance, `daylight_minutes`, `schema_version`).
- `profile` follows Sahana's Intake questions (Q12–Q15). There is no shared profile format
  yet (RULES.md request D4). Experience codes: `rarely`, `few_per_year`, `monthly`, `weekly`.
- **Trail facts** (distance, climb, exposure, closed and icy months) are **not copied** into
  the trips. The Checker reads them from `data/clean/trails.csv` by `trail_id`, as it will in
  the app. The answers were worked out with Hussain's data from PR #8.

## Made-up values

- Weather, sun times, closures and alerts are invented test inputs. Sun times are close to
  real but not exact; only the times written in the file matter.
- Hike durations use a simple fixed formula (2 mph plus 30 min per 1,000 ft of climb) so each
  plan is consistent. They are not predictions; the real Planner uses the hike-time tool.

## Rules for this set

The proposal says test sets are fixed so results can't be tuned after the fact:

- **Don't change an answer to make the Checker pass.** If an answer is wrong, fix it in its own
  commit that says why.
- **If a rule's number changes in RULES.md** (after team review), update the affected trips in
  the same pull request, and say which ones.
- Every answer was checked twice: written by hand, then compared with a separate script that
  applies RULES.md literally. That check found one gap in the rules, not in the trips (U10:
  `good` hikers had no daily limit), fixed in RULES.md.

## Checks on this set

`tests/supriya/test_safety_trips.py` checks the set itself: 40 trips with unique IDs, at least
16 safe and 16 unsafe, status matches flags, every rule tested, valid profiles, times in order
with time zones, 1 to 3 hikes per day, and trail IDs that exist in `trails.csv` (skipped until
Hussain's trails are on `main`).

```bash
python -m pytest tests/supriya -q
```
