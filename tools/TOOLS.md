# MCP tools

**Owner:** Hussain Al Shabib · **Workstream:** Data and tools
**Status:** Tools 1–4 and 7 are **real** (Nov 14, `tools/real.py`). Tools 5–6 come with the Conditions agent (Nov 20).

The Trip Planner, Safety checker and Conditions agent get every number from these tools,
never from an LLM (CLAUDE.md). This file is the agreement on **tool names, inputs and outputs**.

| When | What |
|---|---|
| **Fri Nov 13** | **Placeholder versions**: same names, inputs and output models, returning fixed sample answers, so the Planner can be built now. |
| **Tue Nov 17** | **Real versions** of tools 1–4 and 7 (trails, hike time, sun times, daylight, driving time), with tests. **Done Nov 14.** |
| **Fri Nov 20** | **Real versions** of tools 5–6 (conditions, weather window), with the Conditions agent. |

Switching from placeholder to real needs **no change** in the code that calls the tools.

## Running the MCP server

The tools are served by an MCP server in `tools/server.py` (package `mcp==2.3.0`). It serves exactly
the tools in `tools.TOOL_SPECS` and runs every call through `tools.call_tool`, so the server, the
in-process runner and the tests share one implementation and one set of input checks.

```bash
python -m tools.server          # from the repo root; speaks MCP over stdin/stdout
```

- Any MCP client can start it this way, e.g. the MCP Inspector
  (`npx @modelcontextprotocol/inspector python -m tools.server`) or Claude Desktop.
- Each answer comes back as JSON text **and** as `structured_content`. `list_trails` returns a
  list, so its structured content is `{"items": [...]}`.
- A bad input (unknown trail, missing timezone, ...) is returned as a tool error with the plain
  message (`is_error = true`), not as a crash.
- The orchestration runner (#23) can keep calling `tools.call_tool` in-process; the server is for
  MCP clients and the demo.

## Rules for every tool

- **Numbers come from code.** Trail data from `data/clean/trails.csv`, sun times calculated,
  weather from the National Weather Service, driving time from OpenRouteService.
- **Outputs are Pydantic models** (in `tools/models.py`), frozen, with unknown fields rejected, like
  the shared formats. They reuse `Provenance` from `schemas/base.py` and serialize to JSON for MCP.
  `get_conditions` returns the shared `Conditions` model itself.
- **Every answer's `provenance.source` starts with `mcp:`**, e.g.
  `mcp:list_trails (data/clean/trails.csv)`. The Reviewer (#13) sends a plan back if a hike's
  numbers don't come from an `mcp:` source.
- **Placeholders say `mcp:placeholder`.** That still starts with `mcp:`, so the Reviewer will
  **reject `mcp:placeholder` outside test and demo mode** (Vidhatri, in the Reviewer). Fake data
  can never reach a real user's plan.
- **Times must be timezone-aware.** A naive time (no timezone) is rejected with a plain error.
  The park sets the time zone for every answer: Yosemite `America/Los_Angeles`, Acadia
  `America/New_York`.
- **Errors are plain and specific**, e.g. `unknown trail_id: yose-foo`. A tool never guesses.
- **Offline tests use fakes.** Live calls (NWS, OpenRouteService) only run in tests marked `live`.
- `park_code` is `"yose"` or `"acad"`. `trail_id` is one of the 30 IDs in
  `data/clean/trails.csv` (e.g. `yose-mist-vernal`). `campground_id` is one of the 4 RIDB IDs.

## Who may call what

The runner gives each agent a tool allow-list (Vidhatri, #23):

| Agent | Tools |
|---|---|
| Planner | 1 `list_trails`, 2 `hike_times`, 3 `sun_times`, 4 `daylight_left`, 6 `weather_window_score`, 7 `driving_time` |
| Conditions agent | 3 `sun_times`, 5 `get_conditions` |
| Safety | none: reads `Conditions` and `trails.csv`, so a tool change can't change what counts as safe |
| Confirmation Reader, Notifier | none |

**T5 (decided):** the Planner keeps `weather_window_score` (tool 6) for comfort ranking, so the
LLM never ranks hours from raw values. Vidhatri adds it to the Planner's list in the runner once
the tool exists.

## The tools

| # | Tool | Answers the question | Main user |
|---|---|---|---|
| 1 | `list_trails` | Which trails are in this park, and are they open on this date? | Planner |
| 2 | `hike_times` | How long will this hike take, and when will they be back? | Planner, Check-in |
| 3 | `sun_times` | When are sunrise and sunset? | Conditions, Planner |
| 4 | `daylight_left` | How much daylight is left at this time? | Planner |
| 5 | `get_conditions` | What are the weather, sun and closures for this park and day? | Conditions agent |
| 6 | `weather_window_score` | How comfortable is the weather during this hike? | Planner (comfort only) |
| 7 | `driving_time` | How long is the drive to a trailhead, from the campground or the previous trailhead? | Planner |

### 1. `list_trails(park_code, date=None) -> list[TrailInfo]`

Trails for one park, with the numbers and flags the Planner needs.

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
  "recommended_on_date": false,
  "icy_on_date": false,
  "access_extra_on_date": {"miles": 0.0, "gain_ft": 0},
  "provenance": {"source": "mcp:list_trails (data/clean/trails.csv)", "fetched_at": "2026-11-12T00:31:00Z"}
}
```

The `*_on_date` fields are filled only when `date` is given (otherwise `null`):

- **`open_on_date`** uses **the same rule as Safety's `season` check**: false when the month is in
  `closed_months` **or** `uncertain_months`. Uncertain months count as closed (the safe side).
- **`recommended_on_date`**: the month is in `season_ok_months` (also inside NPS's recommended
  seasons for Acadia). A trail can be open but outside its recommended season.
- **`icy_on_date`**: the month is in `icy_months`.
- **`access_extra_on_date`**: extra walking just to reach the trailhead that month, e.g. Mariposa
  Grove has no shuttle Dec 1–Apr 15 (+4.0 mi, +500 ft). `hike_times` adds it automatically.
- `overlaps_with`: don't plan two of these on the same day.
- Live closures (NPS alerts) are **not** here; they are in `Conditions.closures` (tool 5).

### 2. `hike_times(trail_id, start_time, pace_factor=1.0) -> HikeTimes`

How long the hike takes. The output maps directly onto `Hike` in `schemas/hike_plan.py`, so the
Planner copies its numbers from this one tool and the Reviewer can re-run it with the same inputs.

**Inputs:**
- `trail_id`
- `start_time`: timezone-aware; naive times are rejected
- `pace_factor`: multiplies the moving time (1.0 = average hiker, 1.25 = 25% slower). Allowed
  range 0.5–2.0. **The Planner's code sets it from the fitness level through a fixed table**
  (Intake doesn't ask about speed, and the LLM never sets it). The value used is returned.

**How it's calculated:**
1. **Moving time:** Tobler's hiking function, `speed (km/h) = 6 × exp(−3.5 × |slope + 0.05|)`,
   on every 30 m step of the trail's USGS elevation profile. Steep steps count as slower, and
   gentle downhill as slightly faster. For out-and-back trails, the profile is walked out and back.
   The total is multiplied by the **trail factor 1.4** and by `pace_factor`.
   - **Why 1.4:** Tobler's speeds are for steady walking; real trails add stairs, rough footing,
     crowds and stops. Calibrated on the NPS published times for 24 of our trails: with 1.4,
     21 of 24 fall within the NPS range (±10%), versus 13 of 24 with no factor. All the misses
     without it were **too fast**, the unsafe direction for the daylight rule and check-in. The
     test `test_hike_times_match_nps_published_times` fails if a change breaks this.
2. **Winter access walk:** if `start_time` falls in the trail's `access_extra_months`, the access
   walk (e.g. Mariposa Grove, 2 mi each way, 500 ft up on the way in) is added to the distance,
   climb and moving time, also with Tobler.
3. **Rest:** **10 minutes per hour of moving time**, prorated (e.g. 3 h moving → 30 min rest).
4. `est_duration_minutes` = moving + rest, **rounded up to the next 5 minutes**.
5. **Never shorter than NPS (Supriya's choice on #82):** for the 24 trails with an NPS published
   time (`data/manual/nps_hike_times.json`), the trail part is at least NPS's **shortest** time
   (times `pace_factor` for a slower hiker; a faster hiker still gets the NPS time), plus any
   access walk. Then `est_duration_minutes` and `expected_return` are raised, `moving_minutes`
   and `rest_minutes` stay the Tobler numbers, and the source says
   `mcp:hike_times (Tobler, raised to the NPS minimum time)`. Why: a planned time that is too
   short makes the before-dark check too optimistic, and the Check-in timer would report a hiker
   on a normal pace as late (a false alarm to their emergency contacts). Example: Grizzly Giant
   70 → 90 min in July.

**Output:**

```json
{
  "trail_id": "yose-grizzly-giant",
  "name": "Grizzly Giant Loop (Mariposa Grove)",
  "distance_miles": 5.87,
  "elevation_gain_ft": 822,
  "access_extra_included": true,
  "pace_factor": 1.0,
  "moving_minutes": 128,
  "rest_minutes": 21,
  "est_duration_minutes": 150,
  "start_time": "2027-01-10T09:00:00-08:00",
  "turnaround_time": null,
  "expected_return": "2027-01-10T11:30:00-08:00",
  "provenance": {"source": "mcp:hike_times (Tobler)", "fetched_at": "2026-11-13T16:00:00Z"}
}
```

- `name` is included because `Hike` requires it (Sahana, #25).
- `distance_miles` and `elevation_gain_ft` are the numbers **actually used**, including any access
  walk. These go into `Hike`, and the Reviewer compares against the same adjusted values.
- `turnaround_time`: when to turn back to finish on time, i.e. the time to reach the far end of
  an out-and-back trail (plus the access walk in). `null` for loops.
- `expected_return` is what Safety's daylight buffer and the Check-in grace period use.

### 3. `sun_times(park_code, date) -> SunTimes`

`sunrise`, `sunset` (timezone-aware) and `daylight_minutes`, calculated by code (solar position,
NOAA method; no web call). Source: `mcp:sun_times (solar position)`. Matches the US Naval
Observatory to the minute on all 10 test dates. It's the astronomical sunset: in Yosemite
Valley the sun goes behind the walls earlier.

### 4. `daylight_left(park_code, date, time) -> DaylightLeft`

`minutes_left` = minutes between `time` and sunset (negative if after sunset), plus `sunset`.
It only measures; Safety's `daylight_buffer` rule decides what is too little.

### 5. `get_conditions(park_code, date) -> Conditions`

One **`Conditions`** object exactly as in `schemas/conditions.py`: temperatures, rain chance, wind,
hourly values, NWS alerts, sun times and closures, each with its own source and time
(`field_provenance`). Code: `tools/conditions.py`; decisions: `docs/decisions/007-conditions-and-closures.md`.

- **Weather:** NWS gridpoint forecast (`tools/weather.py`), split into hours in the park's time zone.
  `forecast_available` is true only when every hour still ahead on that day has temperature, rain
  chance, thunder chance and wind. Otherwise (beyond ~7 days, or a partly covered last day) the
  four weather values are `None` and `hourly` is empty. No forecast is ever invented.
- **Day values:** high/low = max/min hourly temperature; `precip_chance_pct` and `wind_mph` = the
  highest hourly value. `hourly[].gust_mph` is `None` when NWS has no gust (or one below the wind).
- **NWS alerts:** event names of active alerts that overlap the day, e.g. `"Winter Storm Warning"`.
- **Closures:** every announced campground closure from `data/clean/campground_closures.csv`
  (storms and seasons, with `campground_id` and dates), seasonal trail closures
  (`trails.csv`), and NPS alerts matched **by code** with `data/manual/closure_matching.json`: one
  `Closure` per affected trail; a closed access road (Glacier Point Road) closes its trails;
  anything unclear stays park-wide (`trail_id = None`).
- **Errors:** an unknown park is a `ToolError`. When NWS or NPS does not answer, the Conditions
  agent raises `DataUnavailable`.

### 6. `weather_window_score(park_code, date, start_time, end_time) -> WeatherWindow`

**Comfort only, for the Planner** (Supriya, T4). It ranks start times, e.g. cooler morning hours
score higher. **It never decides safe or not safe.** Safety does not read it and checks the raw
hourly values against its own limits, so changing this formula can't change what counts as safe.
If the score is high but Safety flags the hike, Safety wins.

```json
{
  "score": 72,
  "reasons": ["40% chance of thunderstorms at 14:00", "Hot: 91°F at 15:00"],
  "worst_hour": "2027-06-12T14:00:00-07:00",
  "provenance": {"source": "mcp:weather_window_score (nws hourly)", "fetched_at": "2026-11-12T16:00:00Z"}
}
```

**Formula.** Look at every hour from `start_time` to `end_time`. For each kind of discomfort, take
the **worst hour** only (so a long hike isn't punished for being long):

| Kind | Penalty |
|---|---|
| Thunder | 0.8 points per % chance |
| Rain | 0.4 points per % chance |
| Heat | 2 points per °F above 80°F |
| Cold | 1.5 points per °F below 35°F |
| Wind | 2 points per mph above 15 mph |
| Gusts | 1 point per mph above 25 mph |

`score = 100 - (sum of the worst penalties)`, rounded, never below 0. `reasons` lists each penalty
of 1 point or more, biggest first. `worst_hour` is the hour with the biggest total penalty (null if
none). If **any** hour of the window has no forecast: `"score": null`, `"reasons": ["no forecast yet"]`.

### 7. `driving_time(trail_id, campground_id=None, from_trail_id=None) -> DrivingTime`

`minutes` and `miles` of driving to the trailhead of `trail_id`, from OpenRouteService
`driving-car` (read from `data/clean/driving_times.csv`, built by `scripts/build_driving_times.py`).
**Fallback:** OpenRouteService's road graph leaves out Glacier Point Road (closed for winter when
the graph was built), so the 84 legs to or from Sentinel Dome, Taft Point and Dewey Point come
from **OSRM** (same OpenStreetMap roads). Each answer's `source` says which. Give **exactly one** starting point:

- `campground_id`: the **booked campground** (first hike of the day), or
- `from_trail_id`: the **previous hike's trailhead** (2nd and 3rd hikes of the day; Sahana, #17).

Same-trailhead pairs (e.g. Sentinel Dome → Taft Point) return 0 minutes. Every pair is in one park:
4 × 15 campground pairs + 15 × 14 trailhead pairs per park, about 480 in all. They are looked up
once, cached, and refreshed with the weekly data refresh. A start in the other park (e.g. Upper
Pines → an Acadia trail) is rejected with a plain error.

```json
{"from_campground_id": 232447, "from_trail_id": null, "trail_id": "yose-mist-vernal",
 "minutes": 6, "miles": 1.4,
 "provenance": {"source": "mcp:driving_time (openrouteservice driving-car)", "fetched_at": "2026-11-12T16:00:00Z"}}
```

- The Planner calls it once per leg (camp → hike 1 → hike 2 …), and the Reviewer re-runs the same
  legs. There's no return-to-camp leg unless the Planner asks for one.
- Happy Isles (the Mist Trail trailheads) is closed to private cars, so the drive goes to the
  nearest road point. The walk from there (0.94 mi each way, measured with OpenRouteService
  foot-hiking) is added by `hike_times` all year, through `access_extra` (Sahana, #42).

### Tide windows for Bar Island (helper, Supriya's D5)

Bar Island can only be reached across a gravel bar that is exposed about **1.5 hours before and
after low tide** (NPS); missing it means waiting about 9 hours. `tools/tides.py` (not an MCP tool;
Safety and the Planner import it, no web call):

- `crossing_windows(date, trail_id="acad-bar-island")` → every low-tide window that day: `low_tide`, `start`, `end`,
  `height_ft`, `source`, `fetched_at`.
- `fits_a_window(start_time, expected_return, trail_id="acad-bar-island")` → the window that holds the **whole** hike (out and
  back across the bar), or `None`.
- Data: `data/clean/tides_bar_harbor.csv`, NOAA tide predictions for station 8413320 (Bar Harbor),
  Nov 2026 – Dec 2027 (`scripts/fetch_tides.py`). A date outside that range raises an error rather
  than guessing.
- `trails.csv`: `needs_low_tide` (True only for `acad-bar-island`) and `tide_window_hours` (1.5).
  The window length is read from `tide_window_hours`, so the 1.5 lives only in the CSV
  (`window_hours(trail_id)`); a trail that doesn't need a low tide raises an error.
- **Tide is not the only check.** `crossing_windows` also returns night windows (e.g. 23:11–02:11
  on Dec 3), and `fits_a_window` says yes to a hike inside one. Safety's daylight rule must still
  apply to Bar Island (Vidhatri, #55).

Example, Dec 3 2026: low tide 12:19, crossing window 10:49–13:49. An 11:00 start (50-minute hike)
fits; a 13:00 start doesn't.

### Typical weather by month (helper, issue #20)

For trips more than ~7 days away there is no forecast yet. Supriya's plan on #20: plan right away,
do an **early weather check on typical weather for that month**, then check again with the real
forecast about 7 days before. `tools/climate.py` (not an MCP tool; Safety imports it, no web call):

- `typical_weather(park_code, month)` → `avg_high_f`, `avg_low_f`, `avg_precip_in` (monthly total),
  `avg_wet_days` (days with ≥ 0.10 in), `wet_days_years`, `avg_days_90f` (days with a high of
  90°F or more), `days_90f_years`, `station_name`, `station_elev_ft`,
  `provenance`.
- Data: `data/clean/climate_by_month.csv` (`scripts/fetch_climate.py`): **NOAA 1991–2020 climate
  normals** for the station in each park, Yosemite Park HQ (USC00049855, Yosemite Valley, 4,018 ft)
  and Acadia NP (USC00170100, 470 ft), through the ACIS service of NOAA's Regional Climate Centers.
  NOAA's own normals file server was down for maintenance on 2026-11-18; the numbers are the same.
- High, low and precipitation are the official normals. Wet days have no official normal we can get,
  so they are averaged from the same station's monthly counts for 1991–2020, skipping months with
  more than 3 missing days (`wet_days_years` says how many years were used).
- **Not a forecast.** It never goes into `Conditions`, and the forecast replaces it once it exists.
  One station per park: summits are colder and windier than the station.

Hot days matter in summer: Yosemite Valley's July average high is 89.2°F, but about 14 July days
reach 90°F (17 in August). Acadia averages at most about 1 such day a month.

Example, December: Yosemite Valley 45.9°F / 27.8°F, 5.6 in, about 7 wet days; Acadia 37.8°F /
22.4°F, 5.7 in, about 9 wet days.

### How the real tools were checked (known correct answers)

| Tool | Checked against | Result |
|---|---|---|
| `hike_times` | Tobler's formula on slopes with exact answers; NPS published hike times for 24 trails | exact; 21 of 24 within the NPS range |
| `sun_times`, `daylight_left` | US Naval Observatory sunrise and sunset, both parks, 5 dates incl. solstice, equinoxes and the DST change (`tests/hussain/fixtures/usno_sun_times.json`) | all 10 within 0 minutes |
| `driving_time` | every leg present (480); Glacier Point Road trailheads about an hour from the Valley (NPS) | all pairs present; 68 min Upper Pines → Sentinel Dome |

## Open questions

- **D2 (Francesca):** the hourly field in `Conditions`. Supriya agreed to the proposed shape on #4;
  planned for schema 2.1.0.

All of T1–T5 are decided (see What changed).

## What changed

**After review on #17 (Vidhatri, Supriya), 2026-11-12:**

| Change | Asked by |
|---|---|
| Every `source` starts with `mcp:`; placeholders are rejected outside test and demo mode | Vidhatri |
| Outputs are Pydantic models reusing `Provenance`; `hike_times` maps onto `Hike` | Vidhatri (T3) |
| `hike_times` adds the winter access walk and returns the distance and climb it used | Vidhatri |
| Rest allowance stated: 10 min per hour of moving time; total rounded up to 5 min | Vidhatri |
| `pace_factor` is set by the Planner's code from fitness, and returned | Vidhatri (T1) |
| Driving time always from the booked campground | Vidhatri (T2) |
| Naive times are rejected | Vidhatri |
| `open_on_date` uses Safety's `season` rule; new `recommended_on_date` | Vidhatri |
| Beyond-forecast behavior follows #4 (`forecast_available`) | Vidhatri |
| Weather score is comfort-only; Safety reads raw hourly values (D2) | Supriya (T4) |
| Allow-list table; new open question T5 | Vidhatri |

**Second round (Sahana, Supriya, Vidhatri), 2026-11-12:**

| Change | Asked by |
|---|---|
| T5 decided: keep `weather_window_score`, on the Planner's allow-list | Sahana, Vidhatri |
| `driving_time` also starts from the previous trailhead (`from_trail_id`) | Sahana, Vidhatri |
| `hike_times` returns `name` (required by `Hike`) | Sahana (#25) |
