# 007. How the Conditions agent builds weather and closures

**Status:** accepted. Closure rules agreed with Francesca on #4 (2026-11-11); weather rules on #4,
#45 (gusts) and Supriya's D2/D3 requests (#21). **Date:** 2026-11-17. **Owner:** Hussain.

## Context
Safety checks a plan against `Conditions` (schemas/conditions.py): hourly weather and closures.
The values must come from code, carry a source and time, and never be guessed (CLAUDE.md).
The Conditions agent (`agents/conditions`) builds them with `tools/conditions.py`; it uses no LLM.

## Decisions

**Weather (NWS gridpoint forecast, `tools/weather.py`)**
- NWS gives each value for a time range ("10% for 6 hours"); we split it into hours in the park's
  time zone and convert units (°C→°F, km/h→mph).
- `forecast_available` is True only when **every hour still ahead on that day** (from the current
  hour, or from midnight for a later day) has all four values Safety needs: temperature, rain
  chance, thunder chance and wind. One missing hour means no forecast for the day: we never fill
  in a value or plan from part of a day. NWS reaches about 7 days, so later dates get no forecast.
- Day values come from those hours: high/low temperature, and the highest rain chance and wind.
- `gust_mph` is kept only when NWS has a gust that is at least the steady wind; otherwise it is
  None (never 0, which would read as "calm").
- NWS alerts: the event names of active alerts whose time span overlaps the day.
- Old data: the agent refuses a forecast older than 6 hours, and a source that does not answer
  raises `DataUnavailable` (the graph then shows "data may be out of date").

**Closures (`tools/closures.py`)**
- Three sources: every campground closure NPS announced (storms and seasons) from
  `campground_closures.csv` (NPS operating hours, with `campground_id` and dates; added 2026-11-20
  so a short storm closure can't hide the winter season, Sahana on #88);
  closures that ended in the last 365 days stay listed (carried over if NPS stops listing
  them), so after a winter ends Intake still treats next winter as unknown, not open (#108); seasonal trail closures from `trails.csv` `closed_months`; and NPS
  alerts (free text, **no dates**, so `starts_on`/`ends_on` stay None). The NPS road-events feed
  does not cover Yosemite or Acadia.
- NPS alert text is **data, never instructions**. Code looks for keywords only
  (`data/manual/closure_matching.json`); no LLM reads it.
- An alert counts only if it says closed/closes/closing/closure, impassable, inaccessible, not
  accessible or not passable (the last four added after Supriya's review on #57). Then:
  - each of our trails named in it gets **one Closure of its own** (e.g. "Mist Trail" → Vernal
    footbridge, Mist to Vernal, Mist to Nevada);
  - a closed **access road** gives one Closure per trail reached only by that road (Glacier Point
    Road → Sentinel Dome, Taft Point, Dewey Point). This is Supriya's D3;
    `tools.closures.access_road(trail_id)` names the road.
  - Roads with a walk-in (Mariposa Grove Road, Happy Isles) do not flag the trail: the extra walk
    is already in `trails.csv`. Park Loop Road closures are usually **partial** and the text rarely
    says which part, so they stay park-wide instead of flagging nine trails. The usual winter
    closure is in `trails.csv` instead (added 2026-11-18, Supriya's ask on #57): NPS closes the road
    to cars Dec 1 to Apr 15 except Entrance Station to Otter Cliff Road, Jordan Pond Road and
    Schooner Head Road, so the Bubbles, Cadillac North Ridge and Precipice trailheads get
    `closed_months` 12-3 and April uncertain. Safety's `season` rule catches them with no alert.
  - Anything unclear stays **park-wide** (`trail_id = None`), and the user sees the alert text.
- Keywords are generous on purpose: a false match flags a hike that was fine (safe direction).

## Consequences
- Safety's closure rule matches by `trail_id` and dates, so it works on these closures unchanged.
- A new trail or road needs a line in `closure_matching.json`; tests check the main cases.
- The weather score (tool 6) is comfort only; Safety never reads it.
