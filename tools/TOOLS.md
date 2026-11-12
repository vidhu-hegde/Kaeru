# MCP tools — proposal

**Owner:** Hussain Al Shabib · **Workstream:** Data and tools · **Status:** Proposal, waiting for review (Sahana, Vidhatri)

The Trip Planner, Safety checker and Conditions agent get every number from these tools,
never from an LLM (CLAUDE.md). This file is the agreement on **tool names, inputs and outputs**.
Once it is approved:

| When | What |
|---|---|
| **Fri Nov 13** | **Placeholder versions**: same names, inputs and output shapes, returning fixed sample answers, so the Planner can be built against them now. |
| **Tue Nov 17** | **Real versions** of tools 1–4 and 7 (trails, hike time, sun times, daylight, driving time), with tests. |
| **Fri Nov 20** | **Real versions** of tools 5–6 (conditions, weather window), with the Conditions agent. |

Switching from placeholder to real needs **no change** in the code that calls the tools.

## Rules for every tool

- **Numbers come from code.** Trail data from `data/clean/trails.csv`, sun times calculated,
  weather from the National Weather Service, driving time from OpenRouteService.
- **Every answer carries `source` and `fetched_at`**, using the `Provenance` shape from
  `schemas/base.py`. Placeholder answers say `"source": "mcp:placeholder"` so they can never be
  mistaken for real data.
- **Times are timezone-aware.** Yosemite uses `America/Los_Angeles` and Acadia uses
  `America/New_York`. The park sets the time zone; callers never pass one.
- **Errors are plain and specific**, e.g. `unknown trail_id: yose-foo`. A tool never guesses.
- **Offline tests use fakes.** Live calls (NWS, OpenRouteService) only run in tests marked `live`.
- `park_code` is `"yose"` or `"acad"`. `trail_id` is one of the 30 IDs in
  `data/clean/trails.csv` (e.g. `yose-mist-vernal`). `campground_id` is one of the 4 RIDB IDs.

## The tools

| # | Tool | Answers the question | Main user |
|---|---|---|---|
| 1 | `list_trails` | Which trails are in this park, and are they open on this date? | Planner |
| 2 | `hike_times` | How long will this hike take, and when will they be back? | Planner, Check-in |
| 3 | `sun_times` | When are sunrise and sunset? | Conditions, Planner |
| 4 | `daylight_left` | How much daylight is left at this time? | Safety |
| 5 | `get_conditions` | What are the weather, sun and closures for this park and day? | Planner, Safety |
| 6 | `weather_window_score` | How good is the weather during this hike? | Planner, Safety |
| 7 | `driving_time` | How long is the drive from the campground to the trailhead? | Planner |

### 1. `list_trails(park_code, date=None)`

Trails for one park, with the numbers and flags the Planner and Safety need.

**Input:** `park_code`, and optionally `date` (`YYYY-MM-DD`).

**Output:** a list with one entry per trail:

```json
{
  "trail_id": "yose-mist-vernal",
  "name": "Mist Trail to top of Vernal Fall",
  "distance_miles": 2.96,
  "elevation_gain_ft": 1186,
  "difficulty": "hard",
  "technical": false,
  "cliff_exposure": true,
  "storm_exposure": false,
  "overlaps_with": ["yose-mist-nevada", "yose-vernal-footbridge"],
  "hazards": ["Steep granite stairway ...", "Top of Vernal Fall: ..."],
  "trailhead_lat": 37.73282,
  "trailhead_lon": -119.55778,
  "open_on_date": false,
  "icy_on_date": false,
  "extra_access_miles": 0,
  "extra_access_gain_ft": 0,
  "provenance": {"source": "data/clean/trails.csv", "fetched_at": "2026-11-12T00:31:00Z"}
}
```

- `open_on_date`, `icy_on_date` and `extra_access_*` are only filled when `date` is given (from
  `season_ok_months`, `icy_months` and `access_extra_*` in `trails.csv`). Without a date they are
  `null`.
- `extra_access_*` is extra walking just to reach the trailhead, e.g. Mariposa Grove has no
  shuttle Dec 1–Apr 15 (+4 mi, +500 ft). The Planner adds it to the hike.
- `overlaps_with`: don't plan two of these on the same day.
- Live closures (NPS alerts) are **not** here; they come in `get_conditions` (tool 5).

### 2. `hike_times(trail_id, start_time, pace_factor=1.0)`

How long the hike takes, using **Tobler's hiking function** on the trail's real elevation profile
(USGS points every 30 m), so steep sections count as slower.

**Input:** `trail_id`, `start_time` (timezone-aware), `pace_factor` (1.0 = average hiker,
1.25 = 25% slower; allowed range 0.5–2.0).

**Output:** the same field names as `Hike` in `schemas/hike_plan.py`:

```json
{
  "trail_id": "yose-mist-vernal",
  "est_duration_minutes": 150,
  "turnaround_time": "2027-06-12T09:15:00-07:00",
  "expected_return": "2027-06-12T10:30:00-07:00",
  "provenance": {"source": "mcp:math_tools (Tobler)", "fetched_at": "2026-11-12T16:00:00Z"}
}
```

- `turnaround_time` is the time to reach the far end (out-and-back trails). It is `null` for loops.
- Includes a short rest allowance per hour of hiking (the exact value is stated in the tool's docs).

### 3. `sun_times(park_code, date)`

**Output:** `sunrise`, `sunset` (timezone-aware) and `daylight_minutes`, calculated by code (solar
position, no web call). The source is `"mcp:math_tools (sun position)"`, which matches the
Conditions example.

### 4. `daylight_left(park_code, date, time)`

**Output:** `minutes_left` = minutes between `time` and sunset (negative if after sunset), plus
`sunset`. Safety decides whether that is too little; this tool only measures.

### 5. `get_conditions(park_code, date)`

**Output:** one **`Conditions`** object exactly as in `schemas/conditions.py`: temperatures, rain
chance, wind, NWS alerts, sun times and closures, each with its own source and time
(`field_provenance`).

- **Closures:** campground closure dates, NPS alerts and seasonal trail closures. Trail closures
  are matched to `trail_id` **by code**. One alert can produce one `Closure` per affected trail. An
  alert that isn't clearly about one of our trails stays park-wide (`trail_id = null`).
- **Beyond the forecast:** NWS only forecasts about 7 days ahead. For later dates, how this is
  represented is still being decided on #4 (optional weather fields plus a `forecast_available`
  flag was proposed). It will never invent a forecast.

### 6. `weather_window_score(park_code, date, start_time, end_time)`

How good the weather is **during the hike itself**, from the hourly NWS forecast.

**Output:**

```json
{
  "score": 72,
  "reasons": ["40% chance of thunderstorms after 14:00", "High 91°F at 15:00"],
  "worst_hour": "2027-06-12T14:00:00-07:00",
  "provenance": {"source": "nws hourly forecast", "fetched_at": "2026-11-12T16:00:00Z"}
}
```

- `score` runs from 0 (bad) to 100 (good). The scoring formula will be written in this file and
  agreed with Supriya so it doesn't overlap the Safety rules (**Safety decides pass or flag**).
- Same ~7-day limit as tool 5. Beyond it, the answer is `"score": null` with the reason "no
  forecast yet".

### 7. `driving_time(campground_id, trail_id)`

**Output:** `minutes` and `miles` from the campground to the trailhead, from OpenRouteService
`driving-car`, cached so the same trip is only looked up once.

```json
{"minutes": 12, "miles": 4.1,
 "provenance": {"source": "openrouteservice driving-car", "fetched_at": "2026-11-12T16:00:00Z"}}
```

## Open questions

- **T1 (Sahana): pace.** Intake saves max miles and climb per day, but not hiking speed. Is
  `pace_factor` okay, and who sets it: Intake (from the fitness answers), the Planner, or a
  default of 1.0?
- **T2 (Sahana): starting point.** Is it fine to always measure driving time from the user's
  campground?
- **T3 (Sahana, Vidhatri): output format.** Plain dictionaries as above, or the Pydantic objects
  from `schemas/` where one exists (`Conditions`)? Proposal: `Conditions` as the Pydantic object,
  everything else as dictionaries with `provenance`.
- **T4 (Supriya): weather window.** Which weather values should the score use, and which should be
  left to Safety rules only? See also the hourly-weather question on #4.
