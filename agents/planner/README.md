# Trip Planner

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Tue Nov 17

Plans **2 to 3 hikes per day** that fit the hiker's fitness, with start times, and a gear
list for each day. It implements the Orchestrator's port: `plan(PlannerRequest) -> HikePlan`.

## How to use it

```python
from agents.planner import TripPlanner

planner = TripPlanner()
plan = planner.plan(request)  # PlannerRequest from the Orchestrator
# Each day carries its gear list: ("Map or offline trail map", ...)
plan.days[0].gear
```

## How a plan is made

Every number comes from the MCP tools (`list_trails`, `driving_time`, `hike_times`,
`sun_times`), never from an LLM (CLAUDE.md).

1. **Which trails** are open each day: `list_trails(park, date)`.
2. **Drop trails Safety would flag** anyway: fitness, season, ice next to a cliff, iron rungs,
   altitude, tide, wind, and **a trail closed that day** in `Conditions.closures` (e.g. the
   Glacier Point Road alert closing Sentinel Dome, Taft Point and Dewey Point), using
   Supriya's own rule functions (`agents/safety/rules.py`). A road alert with no trail is
   kept, with Safety's warning, as Safety does.
3. **Fill each day with 2 to 3 hikes:**
   - **never the same trail twice in a trip** (the Reviewer's `repeated_trail` rule)
   - if the most rewarding trails leave room for fewer than 2 hikes (often the short arrival
     afternoon), try again with the shortest trails first and keep whichever fits more
   - if there aren't enough different safe trails for 3 a day, every day is capped at 2 so
     they're shared out (5 trails: 2 + 2 + 1, not 3 + 2 and an empty day), and one trail is
     kept for each later day (a beginner in December has 4: 2 + 1 + 1, not 2 + 2 + 0)
   - Safety and daylight always win: a day gets fewer than 2 rather than a late or unsafe hike
   - no two overlapping trails on one day (the Mist Trail routes; Columbia Rock and Upper
     Yosemite Fall)
   - the day's total stays within Safety's day limit
   - every hike is back at least an hour before sunset
   - the first hike starts at 8:00 (12:30 on arrival day, after check-in), never before
     sunrise, and at sunrise on a hot day (85°F or more)
   - drive time from the campground or the previous trailhead, plus 15 minutes between hikes
   - **start time by the weather** (when the day has an hourly forecast): the same hikes are
     also tried starting 1 and 2 hours later and scored with Hussain's weather comfort score
     (`weather_window_score`, 0–100: rain, thunder, heat, cold, wind). A later start is used
     only if the day's least comfortable hike scores **10 or more** higher and every hike is
     still back an hour before sunset. Only the times move, never the trails, so a dry hour
     never turns a real hike into a short walk. The score only ranks start times; Safety
     still decides what is safe.
4. **Run Safety's full `check_plan`** on the result. A flagged hike is dropped, and the plan
   is made again (6 rounds at most). Only flags no hike choice can fix (e.g. no forecast yet,
   `NOT_FIXABLE`) are left for the Orchestrator. That final check is what makes the plan safe:
   the step 2 filter just saves work.
5. **Feedback:** on a revision, a trail named in Safety's or the Reviewer's feedback isn't
   used again.

If no hike is safe (e.g. a storm warning every day), `plan()` raises `NoSafeHikes` with a
plain-words message.

## Pace

`pace_factor` by fitness: beginner 1.2 · moderate 1.1 · good 1.0 · very good 0.9, plus 0.1 if
they rarely hike. Hussain's hike times are already calibrated to NPS times for an average
hiker (#42), so 1.0 is average and slower hikers aren't slowed twice. **Team choice,
Supriya to confirm.**

## Gear list

The National Park Service's **Ten Essentials** (https://www.nps.gov/articles/10essentials.htm),
plus what the day needs: a rain jacket (rain 30% or more), warm layers (low under 40°F), more
water and shade (high of 80°F or more), traction spikes (icy month), a note near cliff
edges, and a packed lunch for 4+ hours of hiking. No forecast yet: a rain jacket and warm
layer, and it says why. No amounts are invented.

The list is in each day's `HikeDay.gear` (schema 2.2.0, #49), so it travels with the plan.
It's added after Safety's checks, so it never changes which hikes are planned.

## Decisions

- **No LLM in v1.** Choosing is code, so plans are testable and explainable. An LLM could
  later pick among the safe options or write the "why" through the shared runner.
- **Safety's rules are the single source** of what "fits". The Planner never has its own copy
  of a limit, so the two can't disagree.
- **Recommended seasons first.** Trails `list_trails` marks open but not recommended that
  month (`recommended_on_date` is False, e.g. Beehive or the Bubbles in December) are only
  used to bring a day up to 2 hikes when nothing recommended fits, never as a 3rd hike
  (Hussain, #48). Ranked last, not skipped, so a beginner in winter isn't left with no hikes.
- **Daylight buffer** is Safety's own `DAYLIGHT_BUFFER_MIN`, not a copy (Supriya, #48).
- **Sunrise and sunset** come from `Conditions` when given (what Safety checks), otherwise
  from `sun_times`.
- **Closures are filtered before choosing** (#57), not only caught by Safety's final check:
  a closed trail never takes a place in the first plan, so no round is spent dropping it.
- **The weather score uses the Conditions' own hourly forecast**, through Hussain's scoring
  code (`tools.conditions.window_score`), not the `weather_window_score` MCP tool, which
  downloads the NWS forecast again. So the score and Safety always read the same hours, and
  planning needs no extra web call. With no hourly forecast (beyond ~7 days, or the stub
  weather) the usual start times are kept.

## Tests

`tests/sahana/test_trip_planner.py` (38 tests): every plan passes Safety for 5 fitness
levels; every hike is within the hiker's band; a beginner gets easy hikes on Dec 3; 2–3 hikes
a day, shared out when trails run short; no repeats; no overlaps; start times and daylight; numbers from the tools; pace;
technical trails; feedback; no safe hikes; no forecast; gear on every day; Safety's daylight
buffer; recommended seasons first; and the Planner running through
the Orchestrator with the real Reviewer (approved at revision 1).

`tests/sahana/test_planner_conditions.py` (10 tests, made-up weather, no web call): a trail
closed that day is never chosen and is left out before choosing; a closure only counts on its
dates; a road alert with no trail still lets the trail be planned; a rainy morning moves the
same hikes later when they still fit; even weather keeps the usual start; better weather
never costs a hike (Dec 5); only a clear margin moves the start; no hourly forecast means no
ranking; the day's comfort is its least comfortable hike.

```bash
python -m pytest tests/sahana/test_trip_planner.py tests/sahana/test_planner_conditions.py -q
```
