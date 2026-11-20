# Safety rules

**Owner:** Supriya Patil · **Workstream:** Safety and ethics · **Due:** Fri Nov 13
**Status:** Draft. Numbers marked **team choice** need sign-off before the test trips are frozen.
**Uses trail columns from Hussain's PR #8** (`storm_exposure`, `cliff_exposure`, `closed_months`,
`uncertain_months`, `icy_months`, `access_extra_*`). Merge #7 and #8 first.

The Safety Checker runs these rules on every hike in a `HikePlan`. **Code decides pass or flag.**
The LLM only explains a flag in plain words, using the numbers the rule recorded
(`SafetyResult.rule_results[].values`). The planner cannot override a flag (CLAUDE.md).

Each rule lists:

- **Rule:** what it checks, in plain words.
- **Flag when:** the exact threshold. Code uses these numbers and nothing else.
- **Reads:** which fields it uses (shared formats in `schemas/`, trail data in `data/clean/trails.csv`).
- **Records:** what goes into `values`, so the explanation and the Reviewer can cite it.
- **Source:** where the threshold comes from. **Team choice** means no outside source sets
  the exact number; we picked it and say so in the report.

## Summary

| ID | Rule | Flag when (short) | Source |
|---|---|---|---|
| `daylight_buffer` | Back before dark | return later than sunset − 60 min, or start before sunrise | Team choice |
| `storm_window` | No storms on the trail | storm warning for the park and day, thunder ≥ 30% in any hour of the hike, or rain ≥ 40% on a storm-exposed trail | NWS (alert types); team choice (30%, 40%) |
| `fitness_per_hike` | Hike fits the hiker | hike difficulty score above the hiker's band | NPS Shenandoah rating |
| `fitness_per_day` | Day fits the hiker | the day's total difficulty score above the hiker's band | NPS Shenandoah rating |
| `technical_trail` | Iron-rung trails | technical trail and (fitness below `good`, or rarely hikes, or rain ≥ 30%) | NPS trail notes; team choice |
| `closure` | Trail is open (announced) | an active NPS closure matches the trail on the hike date | NPS alerts |
| `season` | Trail is open (usual season) | hike month is in the trail's usual or possible closure months | NPS (via `trails.csv`) |
| `icy` | Ice and snow | hike month is an icy month and the trail has cliff exposure (other icy trails pass with a gear warning) | NPS (via `trails.csv`); team choice |
| `heat` | Not too hot | high ≥ 90°F and hike over 2 h, or high ≥ 103°F | NWS heat index categories |
| `wind` | Not too windy | wind ≥ 30 mph or gusts ≥ 40 mph on a cliff- or storm-exposed trail | Team choice |
| `altitude` | High trails for beginners | trail tops out ≥ 8,000 ft and hiker is `beginner` | CDC (altitude illness threshold) |
| `tide` | Tidal crossings | trail needs low tide and the hike doesn't fit one low-tide window (or no tide times for the date) | NPS; NOAA tide predictions |
| `data_fresh` | Data is current | conditions older than 6 h, or hike date beyond the 7-day forecast | CLAUDE.md escalation rule; NWS forecast range |

A hike passes only when **every** rule passes (this matches `SafetyResult`: status is `pass`
exactly when all rule results passed).

---

## Rules

### `daylight_buffer` — back before dark

- **Rule:** The hiker starts after sunrise and is back at least an hour before sunset.
- **Flag when:** `expected_return > sunset − 60 min`, **or** `start_time < sunrise`.
- **Reads:** `Hike.start_time`, `Hike.expected_return`; `Conditions.sunrise`, `Conditions.sunset`.
- **Records:** `return_minutes_before_sunset`, `buffer_required_min` (60), `start_minutes_after_sunrise`.
- **Source:** Team choice. 60 min covers a slow pace or a wrong turn on the way back.
  `expected_return` already comes from the hike-time tool (Tobler), so the buffer is for
  surprises, not pace.
- **Note:** Two Acadia trails mention sunrise/sunset hikes with a headlamp (Cadillac North
  Ridge, Beech Mountain). v1 still flags them; sunrise hikes are out of scope.

### `storm_window` — no storms on the trail

- **Rule:** Don't plan a hike on a day with a storm warning, or on an exposed trail when rain
  is likely.
- **Flag when:**
  1. `Conditions.nws_alerts` contains any of: Severe Thunderstorm Warning or Watch, Tornado
     Warning or Watch, Flash Flood Warning or Watch, Winter Storm Warning, Blizzard Warning,
     High Wind Warning, Coastal Flood Warning (Acadia); **or**
  2. thunderstorm chance ≥ 30% in **any hour of the hike** (from start to planned return),
     on any trail (needs hourly data); **or**
  3. `trails.csv storm_exposure = True` and rain chance ≥ 40% during the hike (with hourly
     data) or for the day (without).
- **Reads:** `Conditions.nws_alerts`, `Conditions.hourly` (`thunder_chance_pct`,
  `precip_chance_pct`), else `Conditions.precip_chance_pct`; `trails.csv storm_exposure`
  (exposed dome, summit or ridge; 7 trails, e.g. Sentinel Dome, the Bubbles, Cadillac ridges).
- **Records:** `matched_alert`, `precip_chance_pct`, `precip_limit_pct` (40), `storm_exposure`,
  `weather_source` (`hourly` or `day`), and with hourly data `thunder_chance_pct`,
  `thunder_limit_pct` (30), `hours_checked`.
- **Source:** Alert names are NWS products (https://www.weather.gov/safety/lightning and the
  NWS alert list). 40% is a team choice: NWS calls 30–50% "chance" and 60–70% "likely".
- **Hourly weather (D2, done Nov 13 with schema 2.1.0):** only the hours the hiker is out
  count, so a morning hike on a day with afternoon storms passes. If the hourly data is
  missing or doesn't cover every hour of the hike, the rule uses the whole-day values, as
  before (it never assumes missing hours are safe). NWS storm alerts still flag the whole day:
  they don't say which hours. **A missing hour means "unknown", not "calm"**: Hussain's tool
  leaves an hour out when NWS has no value for it (never writes 0%), and the rules then fall
  back to the day.
- **Warn (pass) when thunder comes right after the hike (Hussain, #36):** if thunder ≥ 30% in
  any hour from the planned return to return + the Check-in grace period (60 min for hikes of
  3 h or less, else 120 — the same `grace_for` the Check-in Monitor uses), the hike passes and
  records `warning = storm_after_return`, `storm_from`, `back_by`, `grace_minutes`,
  `late_thunder_pct`. The app shows: thunderstorms are possible from about [time]; if you're
  running late, head back early. On storm- or cliff-exposed trails it adds: get off exposed
  summits, domes, ridges and ladders first. Missing hours after the return say nothing.

### `fitness_per_hike` — the hike fits the hiker

- **Rule:** Each hike's difficulty is within what the hiker can do.
- **Difficulty score:** the NPS Shenandoah rating, `sqrt(2 × elevation_gain_ft × distance_miles)`.
  Hussain already computes it (`difficulty_score` in `trails.csv`). We use the number, not
  the easy/moderate/hard label, because the label has only three steps.
- **Hiker's band** (answers O2 for Intake):

  | Step | How the band is set |
  |---|---|
  | 1. Fitness level (Intake Q13) | `beginner` → 50 · `moderate` → 100 · `good` → 150 · `very_good` → no limit |
  | 2. Experience (Q12) | "Rarely or never" moves down one step (beginners stay at 50) |
  | 3. Recent hike (Q14–Q15) | If the recent hike's score is above the band, move up one step. Never more than one step. |

  **Steps:** 50 → 100 → 150 → 200 → no limit. "Move up or down one step" means one place on
  this ladder. `very_good` starts at no limit; nobody else can reach it, so a `good` hiker
  with a strong recent hike goes to 200, not to no limit.

  Band edges are the Shenandoah categories: under 50 easiest, 50–100 moderate,
  100–150 moderately strenuous, 150–200 strenuous, over 200 very strenuous.
- **Flag when:** the hike's score is above the band. Normally the score is `trails.csv
  difficulty_score`. If the hike month is in `access_extra_months`, the extra walk to the
  trailhead is added first: score = `sqrt(2 × (gain + access_extra_gain_ft) × (miles +
  access_extra_miles))`. Example: Grizzly Giant in winter has no shuttle, adding 4 mi and
  500 ft, so its score goes from 35 to about 98.
- **Reads:** `Hike.trail_id` → `trails.csv` `difficulty_score`, `access_extra_*`; the user's
  profile (see D4).
- **Records:** `difficulty_score`, `band_max`, `fitness_level`, `experience`.
- **Source:** NPS Shenandoah, "How to determine hiking difficulty"
  (https://www.nps.gov/shen/planyourvisit/how-to-determine-hiking-difficulty.htm). Which band
  goes with which fitness answer is a team choice.
- **Recent hike score:** worked out from Q14 miles and Q15 climb with the same formula
  (for example, 8 mi with 2,000 ft → `sqrt(2 × 2000 × 8)` ≈ 179). If either answer is "not
  sure" or "haven't hiked", step 3 is skipped.

### `fitness_per_day` — the whole day fits the hiker

- **Rule:** Two or three easy hikes can add up to a hard day.
- **Flag when:** `sqrt(2 × total_gain_ft × total_miles)` for all of that day's hikes is above
  the hiker's band from `fitness_per_hike`, with the band stepped up **once** (a day can be
  one step harder than a single hike, on the same ladder: 50 → 100 → 150 → 200, and 200
  stays 200). `very_good` has no limit. So the day limit is 100 for a beginner, 150 for
  moderate and 200 for good.
- **Why 200 is the top:** found by test trip U10. Without it, one step up from `good` would be
  no limit, and a good hiker could be given any amount of hiking in a day.
- **Reads:** all `Hike` entries in one `HikeDay`.
- **Records:** `day_miles`, `day_gain_ft`, `day_score`, `day_band_max`.
- **Source:** Same formula as above. The one-step allowance is a team choice.
- **Replaces** Sahana's placeholder `max_daily_miles` / `max_daily_climb_ft` table for safety.
  The Planner may still use simple miles and climb limits to choose hikes. If it does, they
  should come from this band so the two never disagree.

### `technical_trail` — iron rungs and ladders

- **Rule:** Trails with iron rungs need a fit, regular hiker and dry rock.
- **Flag when:** `trails.csv technical = True` **and** any of: fitness is `beginner` or
  `moderate`; experience is "Rarely or never"; `precip_chance_pct ≥ 30`.
- **Reads:** `trails.csv technical`; profile; `Conditions.precip_chance_pct`.
- **Records:** `technical`, `fitness_level`, `experience`, `precip_chance_pct`.
- **Source:** The NPS trail notes Hussain copied ("not for wet weather" for the Precipice;
  steep cliff faces on the Beehive). The 30% and the fitness cut-off are team choices.
- **Applies to:** Beehive Loop and Precipice Loop (the only `technical` trails now).
- **Hourly weather:** this rule keeps the whole-day rain chance on purpose. Rain earlier
  in the day leaves iron rungs and rock wet, so only the hike hours isn't enough.

### `closure` — the trail is open

- **Rule:** Don't plan a closed trail.
- **Flag when:** any `Conditions.closures` entry has `trail_id == Hike.trail_id` and the hike
  date is between `starts_on` and `ends_on` (a missing `ends_on` means still closed).
- **Reads:** `Conditions.closures`, `Hike.trail_id`, `HikeDay.date`.
- **Records:** flag: `closure_name`, `closure_status`, `starts_on`, `ends_on`. Road warning: `road`, `alert_text`.
- **Source:** NPS alerts (via the Conditions agent).
- **Road closures (D3, done in #57):** the Conditions agent turns a road closure into one
  closure per trail when the road is the only way in (Glacier Point Road closes Sentinel Dome,
  Taft Point and Dewey Point), so those **flag**. A road alert that names no trail (a partial
  Park Loop Road closure) does **not** block: every hike whose `tools.closures.access_road()`
  is that road **passes with a warning** (`road_alert`) that quotes the NPS alert (links and
  phone numbers removed, first 200
  characters), so the hiker checks the road before driving. Agreed with Vidhu on #57. The
  usual yearly closures are caught by `season` below.

### `season` — the trail is in its usual open season

- **Rule:** Some trails close every year (Glacier Point Road trails in winter, the Mist Trail
  along Vernal Fall in winter). Don't plan them in those months, even if no alert is posted.
- **Flag when:** the hike month is in `trails.csv closed_months` **or** `uncertain_months`
  (months where the road or trail opens or closes depending on snow). Uncertain counts as
  closed: the safe side.
- **Reads:** `trails.csv closed_months`, `uncertain_months`; `HikeDay.date`.
- **Records:** `month`, `closed_months`, `uncertain_months`.
- **Source:** NPS season pages, collected by Hussain in PR #8 (`season_sources` column).
- **Demo note:** On Dec 3 this flags Sentinel Dome, Taft Point, Dewey Point and both Mist
  Trail hikes. A good demo case: the Planner proposes one, Safety flags it, the Planner swaps it.

### `icy` — ice and snow

- **Rule:** NPS warns of ice on many Yosemite trails in winter. Icy rock next to a drop is
  dangerous for anyone. Icy paths without a drop are harder, not forbidden.
- **Flag when:** the hike month is in `trails.csv icy_months` **and** `cliff_exposure = True`.
- **Warn (pass) when:** the hike month is icy and there is no cliff edge. The result passes
  and records `warning = icy_footing`; the app shows: wear shoes with good grip or traction
  spikes, expect slow and slippery sections, turn back if it feels unsafe. Beginners and
  people who rarely hike get one extra sentence to take extra care.
- **Reads:** `trails.csv icy_months`, `cliff_exposure`; profile; `HikeDay.date`.
- **Records:** `month`, `icy_months`, `cliff_exposure`, `fitness_level`, `experience`, and
  `warning` when it warns.
- **Source:** NPS ice and snow warnings (via `trails.csv`). Who is allowed on icy trails is a
  team choice.
- **Why beginners are not blocked (change, Nov 12):** most Yosemite Valley trails are icy in
  December, so blocking beginners left them **no hikes at all** on Dec 3, even a flat 0.9 mi
  boardwalk (Cook's Meadow). People do walk these in winter with the right shoes, so a
  warning fits better than a block. Hard icy trails are still kept from beginners by the
  fitness rules. Trip `U16` became `S18` (pass with a warning).

### `heat` — not too hot

- **Rule:** No long hikes on hot days; no hikes on very hot days.
- **Flag when:** temperature ≥ 90°F and `est_duration_minutes > 120`, **or** temperature ≥ 103°F.
  The temperature is the **hottest hour of the hike** with hourly data, else the day's high
  (`temp_high_f`). So an early hike on a hot day passes.
- **Reads:** `Conditions.hourly` (`temp_f`), else `Conditions.temp_high_f`;
  `Hike.est_duration_minutes`.
- **Records:** `temp_high_f` (the temperature used), `long_hike_limit_f`, `any_hike_limit_f`,
  `est_duration_minutes`, `weather_source`.
- **Source:** NWS heat index categories (https://www.weather.gov/safety/heat-index): 90–103°F
  "extreme caution", 103°F and up "danger". We only have air temperature, not humidity, so
  this underestimates the heat index on humid days. The 2-hour cut-off is a team choice.

### `wind` — not too windy on exposed trails

- **Rule:** Strong wind on cliff edges and open summits is a fall risk.
- **Flag when:** `cliff_exposure` or `storm_exposure` is `True` and (steady wind ≥ 30 mph
  **or** gusts ≥ 40 mph). The wind is the **windiest hour of the hike** with hourly data, else
  the day's `wind_mph`. Gusts are checked only when the hourly data has them (`gust_mph`,
  requested from Francesca as an optional field; Hussain fills it from NWS `windGust`).
  Without gusts, steady wind decides as before.
- **Reads:** `Conditions.hourly` (`wind_mph`), else `Conditions.wind_mph`;
  `trails.csv cliff_exposure`, `storm_exposure`.
- **Records:** `wind_mph` (the wind used), `wind_limit_mph` (30), `cliff_exposure`,
  `storm_exposure`, `weather_source`, and with gust data `gust_mph`, `gust_limit_mph` (40).
- **Source:** Team choice (Nov 13: steady 30 or gusts 40, so dangerous gusts on ledges are
  caught without blocking every breezy afternoon).

### `altitude` — high trails for beginners

- **Rule:** Altitude sickness can start around 8,000 ft. Beginners shouldn't be sent there on
  the first try.
- **Flag when:** `trails.csv max_elevation_ft ≥ 8000` and fitness is `beginner`.
- **Reads:** `trails.csv max_elevation_ft`; profile.
- **Records:** `max_elevation_ft`, `altitude_limit_ft` (8000), `fitness_level`.
- **Source:** CDC Yellow Book, "High-Altitude Travel and Altitude Illness"
  (https://www.cdc.gov/yellow-book/hcp/environmental-hazards-risks/high-altitude-travel-and-altitude-illness.html):
  unacclimatized travelers at 8,000 ft (2,500 m) or higher are at risk of altitude illness.
  Link checked Nov 12, 2026.
- **Cautious on purpose:** the CDC's 8,000 ft is about *sleeping* altitude. Our hikers sleep at
  the campground (about 4,000 ft in Yosemite Valley) and only reach the high point for a short
  time, which is lower risk. We still flag beginners above 8,000 ft as a cautious team choice.
- **Answers O8:** comes from trail data (Hussain's suggestion), so Intake does not need a new
  question. Only Sentinel Dome (8,121 ft) is above the line now.

### `tide` — tidal crossings

- **Rule:** Bar Island can only be crossed about 1.5 hours either side of low tide.
- **Flag when:** the trail needs low tide and the hike does not go out **and** come back
  inside one window (low tide ± `tide_window_hours`). Also flagged when there are no tide
  predictions for the date, or no hike times are given: an unknown window is never safe.
- **Reads:** `trails.csv needs_low_tide`, `tide_window_hours`; `Hike.start_time`,
  `Hike.expected_return`; tide windows from `tools.tides.fits_a_window` (NOAA predictions).
- **Records:** pass: `low_tide_at`, `window_start`, `window_end`, `source`, `fetched_at`.
  Flag: `windows` (that day's windows, so the hiker sees when it would work) or
  `tide_unknown`.
- **Source:** NPS (bar exposed about 1.5 hours either side of low tide); NOAA Tides and
  Currents, Bar Harbor station 8413320 (D5, Hussain, PR #55).
- **Demo day:** Dec 3, 2026, low tide 12:19 pm, so Bar Island is safe 10:49 am to 1:49 pm.

### `data_fresh` — data is current

- **Rule:** Don't check a plan against old or missing data.
- **Flag when:** `Conditions.forecast_available` is False (no forecast yet), **or** any
  `Conditions.field_provenance[*].fetched_at` is more than 6 hours before the check, **or** the
  hike date is more than 7 days ahead (beyond the NWS forecast), **or** there is no Conditions
  for the day at all.
- **Reads:** `Conditions.forecast_available`, `Conditions.field_provenance`, `HikeDay.date`, the
  time of the check.
- **Records:** `forecast_available`, `oldest_fetched_at`, `age_hours`, `days_ahead`.
- **The Planner can't fix this one.** Swapping a hike doesn't make the weather data newer, so
  sending the plan back would only use up the 3 review rounds. The Orchestrator sends it
  straight to the user as "data may be out of date" (`SafetyCheck.planner_can_fix` is False).
  Added after review on #9.
- **Without a forecast, the weather rules don't crash or guess.** `storm_window` still checks
  NWS alerts; the rain, heat and wind parts record `unknown` and don't flag on their own. The
  day is already flagged here, so a plan with unknown weather never passes. Added after review
  on #11.
- **Source:** CLAUDE.md: "Data is stale or a source is down → show a 'data may be out of date'
  warning; do not plan as if fresh." NWS forecasts cover 7 days. The 6 hours is a team choice.
- **Note:** Trips are often booked months ahead. Those plans get this flag until a week
  before, then are re-checked with real forecasts. The explanation should say that.

---

## Data requests

Things these rules need that the data or shared formats don't have yet. Each will become a
comment on the right pull request or an issue for its owner.

| # | Need | For rule | Owner | Until then |
|---|---|---|---|---|
| D1 | ~~An exposed yes/no column~~ **Done in PR #8** (`storm_exposure`, `cliff_exposure`) | `storm_window`, `wind`, `icy` | Hussain | — |
| D2 | ~~Hourly forecast in `Conditions`~~ **Format done in #34 (schema 2.1.0); rules use it.** Hussain fills it in the Conditions agent. | `storm_window`, `heat`, `wind` | Francesca (format), Hussain (data) | Whole-day values when hourly is missing |
| D3 | ~~Access road per trail~~ **Done in PR #57:** `tools.closures.access_road(trail_id)`, and road closures matched to trails by the Conditions agent | `closure` | Hussain | Road alert with no trail: pass with a warning (`road_alert`) |
| D4 | A shared **profile** format with `fitness_level`, `experience`, recent hike stats and contacts (Intake O6) | `fitness_*`, `technical_trail`, `altitude`, Check-in | Francesca, Sahana | Safety takes the profile as a plain dict in tests |
| D5 | **Done (PR #55):** `needs_low_tide` and `tide_window_hours` columns and NOAA tide times (Bar Harbor station) | `tide` | Hussain | — |

## Decisions for Supriya (before the 40 test trips are frozen)

1. **Pass / flag only?** The design doc says Safety returns approve, **modify** or block;
   `SafetyResult` has only `pass` and `flag`. Proposal: keep two states. "Modify" is the
   Planner's job after a flag (CLAUDE.md: Safety decides, the Planner fixes).
2. **Warnings that shouldn't block.** For example, a hike that passes but is close to
   sunset. Proposal: none in v1. Every rule above flags or passes; nothing in between.
   **Update Nov 12:** one exception, `icy` on a trail without a cliff edge passes with a
   gear warning (see the rule). It still counts as a pass in `SafetyResult`.
3. **Team-choice numbers:** who may hike icy trails, uncertain months counted as closed, 60 min daylight, 40% rain on exposed trails, 30% rain on
   technical trails, 30 mph wind, 2 h in heat, 6 h data age, the band per fitness level and
   the one-step daily allowance.
4. **Intake O1 (is one emergency contact required?).** Proposal: **yes.** Without a contact
   the Check-in Monitor has no one to alert, which defeats the safety promise. A user with no
   contact can still get campsite alerts and plans, but cannot press "Start hike".

## Out of scope for v1

Snow, ice and mud (no reliable public source); cold and wind chill; river crossings; wildlife;
group pace. Listed in the report as limits.
