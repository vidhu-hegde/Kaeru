# Planner fitness test (20 profiles)

**Owner:** Sahana Jay · **Target (proposal):** at least 90% of hikes within the hiker's fitness band

```bash
python -m eval.planner_profiles.run     # the table below; exit 1 if the target is missed
python -m eval.run_all                  # the "Planner fitness (20 profiles)" row
```

## What it does

The real Trip Planner plans each of the **20 hikers** in `profiles.json` on **4 trips**: 80 plans.

| Trip | Dates |
|---|---|
| Upper Pines, Yosemite | Dec 3–5, 2026 |
| North Pines, Yosemite | Jul 14–16, 2027 |
| Blackwoods, Acadia | Jul 14–16, 2027 |
| Seawall, Acadia | Oct 5–7, 2027 |

The 20 hikers cover every band (50, 100, 150, 200, no limit) and the edge cases in RULES.md:
- "rarely hikes" moving down a step (but beginners stay at 50);
- a strong recent hike moving up one step, never more;
- a recent hike that scores exactly the band (not above it);
- `good` never reaching "no limit".

Then every hike is checked: is its difficulty within the hiker's band?

## The check is independent

The Planner chooses hikes with Safety's own fitness rules, so asking those rules again would
always say yes. Instead, `run.py`:
- writes the band out again from the numbers in `agents/safety/RULES.md` (`fitness_per_hike`);
- scores each hike from the raw `trails.csv` columns (miles, climb, and the extra winter walk
  to some trailheads) with the NPS Shenandoah formula.

`profiles.json` also gives each hiker's band worked out by hand (with the steps in `why`).
The tests check that the hand answer, `run.py` and Safety all agree. They also give it broken
plans to check it isn't a yes-machine:
- a hike far too hard;
- Grizzly Giant in winter (35 in summer, about 98 with the walk in);
- a day that adds up too hard;
- a missing plan;
- exactly 90% (passes) and 80% (fails).

## Weather

Real forecasts for these dates don't exist yet. So each day gets:
- the park's **typical weather for the month** (NOAA 1991–2020 normals, `tools.climate`);
- real sunrise and sunset (`sun_times`).

`Conditions` has no "typical" mode, so the days are marked as having a forecast. Every source
says "typical weather for the month, not a forecast". The share of days with rain stands in
for the chance of rain, and the wind is set calm (the normals have no wind). So the storm and
wind rules are not tested here: fitness is.

## Result (Nov 21, 2026, on main after #89, #93, #94 and #96)

| | |
|---|---|
| Plans made | **80 of 80** |
| Hikes within the band | **576 of 576 (100%)**, every profile 100% |
| Days above the day limit (`fitness_per_day`) | 0 |
| Days with 2–3 hikes | 229 of 240 (232 before #93) |
| Hardest hike vs the band (hikers with a limit) | median 33%, max 98% |

100% is expected: the Planner filters with Safety's band, so this mostly shows that nothing
between the filter and the final plan lets a harder hike through (retries, the arrival-day
fallback to short trails, gear, the 2–3 a day sharing).

**What the numbers also show:**
- **The 11 one-hike days are all hikers with a 50 or 100 band.** P01, P02, P04 and P06
  (50 band) have 2 each: only a few trails fit, and the Planner never repeats a trail, so a
  day gets 1 hike rather than one too hard. Supriya saw the same on #86. P03, P05 and P07
  (100 band) have 1 each since #93: hikes are never shorter than NPS's shortest time now, so
  one fewer fits before sunset on that day. Both are the safe direction.
- **Bar Island is now planned** (#96): 11 times across the Acadia trips, each inside a low-tide
  window. With it the hike total went from 562 to 576, and the days with 2–3 hikes stayed at
  229.
- **Most hikes are much easier than the band allows** (median 33%). Hikers with a 200 band
  (P14, P15, P17) never get anything above about 71% of it. The trail list has few hard day
  hikes in these months, and the Planner shares trails out over 3 days. It is safe, but a
  strong hiker may find the plan easy. A later Planner change could rank by "closest to the
  band" for strong hikers.
