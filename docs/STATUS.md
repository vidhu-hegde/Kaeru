# Status

One line per phase per workstream: date, phase, state, evidence.

## Monitor and alerts (Francesca)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 0 Setup | done | `.venv` on Python 3.13; packages added to requirements.txt; `python -m pytest tests/francesca -q` green |
| 2026-11-11 | 1 Shared data formats | done (merged in #4) | `pytest tests/francesca/contract -q` → 115 passed; `python -m schemas.export` → 9 files in `schemas/json/`; full offline suite 117 passed; ruff clean |
| 2026-11-11 | 1b Conditions: source per value + closures (Hussain's request) | done (merged in #4) | `pytest tests/francesca/contract -q` → 126 passed; full offline suite 128 passed; ruff clean; closure fields may change after Hussain answers |
| 2026-11-11 | 1c Review fixes on PR #4 (Vidhatri, Hussain) | done (merged in #4) | `pytest tests/francesca/contract -q` and full suite green (see commit); schema 2.0.0: trip_id everywhere, revision, ReviewResult, 3 new events, forecast_available, closure campground_id, trail-ID pattern, tzdata; hourly weather and Python version still open |
| 2026-11-12 | 1d Intake needs (Sahana, PR #5): Watch.trip_id + equipment/vehicle length, UserProfile, Contact | done (merged in #4) | `pytest -m "not live"` → 208 passed; ruff clean; 12 schema files; same unreleased 2.0.0 |
| 2026-11-12 | 1e Review round 3 on PR #4 (Vidhatri): event payload states, merged main | done (merged in #4) | `pytest -m "not live"` → 368 passed, 1 failing = Reviewer test fixed by #26; ruff clean |
| 2026-11-12 | 1f Schema 2.1.0 (issues #19, #32, #33): hourly weather, ConfirmationResult, Alert kinds | done (merged in #34) | `pytest -m "not live"` → 585 passed, 1 failing = Reviewer test fixed by #26; ruff clean; 13 schema files |
| 2026-11-13 | 2 Probe Recreation.gov availability | done; ADR 006 accepted (replay + ask Recreation.gov) | 4 live requests, all HTTP 200; format, statuses and caching recorded; `robots.txt` disallows `/api` (Crawl-delay 10); `pytest -m "not live"` → 653 passed; ruff clean |
| 2026-11-13 | 2b Daily snapshot recorder | not started (by decision) | ADR 006: no automated polling of /api; replay instead |
| 2026-11-14 | 3 Snapshots and replay source | done (merged in #52) | snapshot file format, `SnapshotRepository` (idempotent save, `latest`, `iter_range`), `ReplaySource` driven by the clock, `python -m monitor.import_raw`; the 4 real answers of 13 Nov committed in `data/snapshots/` (7.4 KB); `pytest -m "not live"` → 998 passed; ruff clean; no live call made |
| 2026-11-14 | 4 Monitor and replay | done (merged in #52) | `Monitor.poll` reports each opening once (baseline, reopening, filters, failure keeps state), schedule, synthetic cancellation, Orchestrator adapter; `python -m monitor --replay data/snapshots --inject-cancellation 100 2026-11-20 2026-11-22` prints 1 Opening and 1 Event; `pytest -m "not live"` → 1115 passed; ruff clean; no live call |
| 2026-11-15 | 1g Schema 2.2.0 (PR #45 gusts, PR #48 gear) | done (merged in #49) | `HourlyWeather.gust_mph` and `HikeDay.gear`; `pytest tests/francesca` green; JSON Schemas regenerated; the one-line version assertion in `orchestrator/fakes.py` is a separate commit for Vidhatri |
| 2026-11-18 | 5 Notifier | done (merged in #65) | `Notifier.notify_opening` and `.send`: SMS then email, quiet hours (campsite alerts only; email at once, held without email), never twice per channel, link built by code, LLM text only behind a post-check, SQLite sent log + `history()`; `python -m notifier --demo --channel console` prints one alert; `--check-numbers` lists unverified Twilio numbers; 72 new tests + 1 expected xfail; offline suite 1553 passed, ruff clean. ADR 008 |
| 2026-11-19 | 5b First real message, and the Twilio finding | done (#83) | One real **email** (free Gmail SMTP login) reached an inbox. One real **text** failed with Twilio error 572006: a free trial only sends predefined templates and our alerts are custom text. Decision (ADR 008, 2026-11-19): **email is the live channel for the demo**, SMS stays in the code for a paid account. The SMS error now says why; `--check-numbers` no longer prints a traceback for an empty setting. Issue #84: Intake now asks emergency contacts for an email (#97) |
| 2026-11-20 | 5c Postgres sent log, and a clearer "cannot reach this contact" error | done (merged in #99) | `PostgresSentLog` for hosts with no disk (free Render plan); the sent-log tests have a `live` Postgres variant (run by Vidhatri on a temporary Postgres 17: 4 passed) plus an offline check of the SQL text; the app uses it whenever `DATABASE_URL` is set (#104); a phone-only emergency contact with SMS off fails loudly and the error names the contact reference. Offline suite 1823 passed, ruff clean |
| 2026-11-20 | 6 Walking skeleton: a cancellation becomes one email | done (merged in #100) | `tests/francesca/integration/test_opening_to_alert.py`: saved answers + a fake clock -> Monitor -> Orchestrator poll -> real Notifier on a fake email channel; one alert with the exact campsite link, none on a repeat poll; breaking the replay clock or the link makes it fail. The app's own Monitor now replays saved answers on a clock that moves one step per poll (`MONITOR_REPLAY_DIR`, #104) |
| 2026-11-20 | 7 Alert speed test | done (merged in #101) | `python -m eval.alert_speed --intervals 1 5 15` writes `eval/results/alert_speed.{csv,md}`; every row says `synthetic` (no live polling, ADR 006); metric functions tested on a hand-made timeline; for example with cancellations open 8 min on average, polling every 5 min finds 76% with a median wait of 2.0 min and polling every 15 min finds 45% |
| 2026-11-21 | 7b Kaeru name, and the label on the requests column | done (#105, #101) | Everything the Notifier says to a user now says Kaeru (safety email subjects, the campsite alert text, the writer prompt); the alert speed table says its "requests per hour" is per campground-month |

## Data and tools (Hussain)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 1 API keys | done | RIDB, NPS and OpenRouteService keys in `.env` (not committed); listed in `.env.example` |
| 2026-11-11 | 2 Campground data | done | #2 merged: 4 campgrounds, 841 campsites, `data/clean/data_quality.md` |
| 2026-11-12 | 3 Clean data and gaps | done | #2 and #8 merged: NPS fees, booking links, closures, stay limits with 2027 peak dates; `sources.csv` |
| 2026-11-12 | 5 30 curated trails | done | #7 and #8 merged: `trails.csv`, `trails.geojson`, `trails_quality.md`; `python -m pytest tests/hussain` green (52) |
| 2026-11-12 | 6 MCP server with stub tools | done | spec #17, placeholders #25 and #30, MCP server #31 merged (`python -m tools.server`) |
| 2026-11-13 | 4 Campground IDs with Monitor | done (#38 merged, #32 closed) | Francesca's probe: all 4 IDs answer; 24/24 sample sites match `campsites.csv`; Upper Pines 235 sites both |
| 2026-11-14 | 7 Real math tools | done (#42 merged) | `tools/real.py`: Tobler, NOAA sun, driving table; `python -m pytest tests/hussain` green (100); sun = USNO on 10/10 dates |
| 2026-11-16 | Safety data request D5: Bar Island tides | done (#55 merged) | `data/clean/tides_bar_harbor.csv` (NOAA 8413320, Nov 2026–Dec 2027), `tools/tides.py`, `needs_low_tide` in `trails.csv`; `tests/hussain/test_tides.py` green |
| 2026-11-17 | 8 Conditions agent + tools 5-6 | done (#57 merged) | `agents/conditions`, `tools/weather.py` (NWS hourly), `tools/closures.py` (NPS alerts, campgrounds, roads), `tools/conditions.py`; 24 tests on saved real NWS/NPS answers + 1 live test passed; full offline suite 1433 passed; ruff clean |
| 2026-11-18 | Review follow-ups (#55, #57) | done (#72 merged) | tides read `tide_window_hours`; "impassable" / "not accessible" closures and the Yosemite Falls keyword; Park Loop Road winter `closed_months` for Bubbles, Cadillac North Ridge and Precipice |
| 2026-11-18 | Typical weather by month (#20) | done (#74, #82 merged) | `data/clean/climate_by_month.csv` (24 rows, NOAA 1991-2020 normals), `tools/climate.py`; days of 90 F or more added in #82 (not used by a rule yet) |
| 2026-11-18 | 9 Weekly RIDB refresh (due Nov 24) | done (#75, #82, #94, #110 merged; pre-demo run #111) | `scripts/refresh_data.py`: change report, rollback on a bad download; first real run found the Upper Pines storm closure (Nov 18-20) and site 048 now bookable; `peak_seasons.csv` 2027 and 2028; `campground_closures.csv` with every announced closure, ended ones kept a year (#110); Nov 22 run (#111): NPS moved the Upper Pines storm closure to Nov 18-20, 2027, Upper Pines open for the Nov 24 demo |
| 2026-11-18 | Tools and trail data in the test sets | done (#77, #82 merged) | `python -m eval.run_all`: Tobler 4/4, sun vs USNO 10/10, hike times 21/24 (calibrated on these NPS times), distances 30/30 (6 marked review) |
| 2026-11-20 | NPS minimum hike time | done (#93 merged) | planned time never shorter than NPS's shortest published time (Grizzly Giant 70 -> 90 min); 32 of 180 trail x month x pace cases change; Safety trips unchanged (100%); Great Head exemption still Supriya's call |

## Safety and ethics (Supriya)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 1 Safety rules with thresholds | done | #9 merged: `agents/safety/RULES.md`, 13 rules with sources and data requests |
| 2026-11-12 | 2 40 test trips | done | #10 merged: 16 safe and 24 unsafe after the review swap; `tests/supriya/test_safety_trips.py` green |
| 2026-11-12 | 3 Safety Checker | done | #11 merged: `python -m agents.safety.evaluate` scores 40 of 40; 253 tests pass with #10; handles no forecast |
| 2026-11-12 | 4 Check-in Monitor | done | #12 merged; 10 timed check-in tests: 10 of 10 correct, 0 false alerts. Follow-ups #27 merged (alert by sunset) |
| 2026-11-12 | 5 Reviewer | done | #13 merged; schema 2.0.0 follow-up #26 merged |
| 2026-11-12 | 6 Off-route check | done | #14 merged; 2 simulated GPS hikes, wrong turn found, normal hike quiet |
| 2026-11-12 | 7 Prompt-injection test set | done | #15 merged: 10 emails and scorer; run waits for the Confirmation Reader |
| 2026-11-12 | 8 Prompts for safety AI parts | waiting | branch `supriya/prompts`; waits for the LLM runner (#23) |
| 2026-11-12 | 9 Report section | draft | `docs/report/safety_ethics.md` Rev 1 (local) |
| 2026-11-13 | 10 Ice rule: warn instead of block | in review | #35: ice next to a cliff flags; other icy trails pass with a warning; 549 tests pass; 40 trips now 17 safe / 23 unsafe |
| 2026-11-13 | 10 Ice rule: warn instead of block | done | #35 merged |
| 2026-11-14 | 11 Weather by the hike's hours | done | #36 merged: storm, heat and wind read only the hours the hiker is out |
| 2026-11-17 | 8 Prompts for safety AI parts | done | #51 merged: safety explanation, late-hiker alert and Reviewer check on the LLM runner, each followed by the code text check |
| 2026-11-18 | 12 Storm after the hike, wind gusts | done | #45 merged; #61 tests gusts with the real shared weather format |
| 2026-11-18 | 13 A failed send never stops the alert | done | #68 merged (fixes #66) |
| 2026-11-19 | 14 Tide and road-alert rules | done | #70 (Bar Island only inside a low-tide window) and #71 (a road alert with no trail passes with a warning) merged |
| 2026-11-19 | 7 Prompt-injection run | done | #78 merged: the 10 trick emails through the real booking email box, 0 of 10 tricked (reader's backup rules; the model run waits for the team key, #91) |
| 2026-11-19 | Results re-run on the full app | done | `python -m eval.run_all`: offline suite 1743 passed; 40 trips caught 100%, wrongly blocked 0%, right rule 100%; GPS 2 of 2; check-in 10 of 10 |
| 2026-11-19 | Email is the live alert channel | done | #85 merged: the hiker's reminder says "alert", not "text" (#84) |
| 2026-11-20 | 15 Safety on real plans | done | #86 merged: `python -m eval.safety_trips.real_plans`, 20 of 20 plans pass Safety, the independent re-check and the Reviewer; plans broken on purpose are all caught |
| 2026-11-21 | Great Head and the NPS floor | answered | #93: exempt Great Head (its NPS time includes beach time); the follow-up waits for Hussain |
| 2026-12-04 | 9 Report section | draft | Safety and ethics Rev 3 and my individual contribution, shared with the team outside the repo |
| 2026-12-04 | Kaeru name in the late-hiker messages | open | #103: `agents/checkin/messages.py` and the text check still say TrailMate |
## Orchestration (Vidhatri)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-12 | 1 Orchestration core | ready for review (branch `orchestration/core`) | `python -m pytest tests/vidhatri -q` passes (203 tests, 97% coverage of `orchestrator/` and `llm/`); `python -m orchestrator.demo` runs the whole flow on 10 stub agents; ruff clean. Needs #4 (schemas) merged first. |
| 2026-11-14 | 4 Users, Intake and saved trips | ready for review (branch `orchestration/users-and-intake`) | shared `UserProfile`/`Contact` replace the private ones; trips have an owner; trips and contacts saved (in memory and Postgres, `-m live`); `update_profile`, `delete_user`; real Intake tested behind the port |
| 2026-11-14 | 2 API endpoint list | draft (PR open, needs Rodrigo's yes) | `docs/api.md`, fake responses in `docs/api_examples/`, `tests/vidhatri/test_api_examples.py` |
| 2026-11-14 | 3 Testing harness | ready for review (branch `orchestration/harness`) | `python -m eval.run_all` prints one table: 4 pass, 4 not ready (Reader twice, Planner, Monitor); results in `eval/results/` (not committed); `tests/vidhatri/test_eval_harness.py` |

## App and DevOps (Rodrigo)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-12 | 0 Setup (requirements, .env.example, .gitignore, .gitattributes, Dockerfile on Python 3.13) | ready for review (PR #16) | `python -m pytest tests/rodrigo -q` green; full offline suite green after merging main; ruff clean |
| 2026-11-12 | 1 Postgres in Docker Compose | ready for review (PR #16) | `docker compose up --build` starts Postgres 16 + app; `db/init/` loads data/clean (4 campgrounds, 841 campsites, 116 sources), also tested with the new campground columns from PR #8; `/health` reports the database |
| 2026-11-14 | Review fixes on PR #16 (Vidhatri) and merge of main | ready for review (PR #16) | database only on 127.0.0.1:5433; health check uses $PORT; trails table loads 30 trails; langgraph-checkpoint-postgres added so the Postgres checkpointer imports; full offline suite green; ruff clean |
| 2026-11-15 | Orchestrator fixes for the real agents (Vidhatri) | ready for review | `NO_SAFE_HIKES` escalation shows the plain-words message instead of a generic agent error; `plan_notes` turns a passing warning (icy footing, storms after the hike) into the user's words; the stub Notifier key includes `first_seen_at`; 6 new tests; full offline suite green; ruff clean |
| 2026-11-16 | Web API, accounts and scheduler (Vidhatri) | ready for review | `app/api.py`, `app/auth.py`, `app/wiring.py`, `orchestrator/scheduler.py`; every endpoint in docs/api.md except alert history (waits for the Notifier); 27 offline tests and 3 live (Postgres) tests; stubs still stand in for the Monitor, Notifier, Reader, Conditions, Planner and Safety, and alerts do not reach phones yet (`/api/v1/status` says so) |
| 2026-11-16 | Check-in tick no longer holds the Orchestrator's lock (Vidhatri) | ready for review (on PR #53) | a slow tick (alerting contacts, maybe with an AI call) does not block other requests; 'I'm back' during a tick waits its turn and wins; 3 new tests; full offline suite green |

## Intake, Planner and Reader (Sahana)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-12 | 1 Intake questions | done (#5, #29 merged) | `agents/intake/QUESTIONS.md`; one question at a time, answers re-checked when one changes |
| 2026-11-17 | 2 Intake memory | done (#46, #47, #54 merged) | `forget(trip_id)`, Postgres store for unfinished conversations, deleted after 30 days; middle of each recent-hike range |
| 2026-11-17 | 3 Trip Planner | done (#48 merged) | hikes pass Safety's rules, start times, gear list; every number from `hike_times` with its source |
| 2026-11-18 | 4 Confirmation Reader | done (#58 merged; in the app via #73) | 89 Reader tests; backup rules: 77 of 78 fields and 14 of 15 outcomes, 0 of 10 trick emails worked. **The model itself is not scored yet** (needs the team key, #91) |
| 2026-11-20 | 5 Planner uses conditions | done (#89, #96 merged) | closed trails left out; start times by weather comfort (real weather: 2 of 18 days moved); Bar Island inside a low-tide window |
| 2026-11-22 | 6 Planner fitness test | done (#90, #106 merged) | `python -m eval.planner_profiles.run`: 576 of 576 hikes within the band, 80 of 80 plans, 229 of 240 days with 2–3 hikes, 0 days over the limit |
| 2026-11-22 | 7 Intake: contacts and closures | done (#88, #97, #108 merged) | an email for every emergency contact; every announced closure checked; no reopening date is ever guessed |
| 2026-11-22 | 8 Planner error type | done (#109 merged) | `NoSafeHikes` subclasses the Orchestrator's own |
