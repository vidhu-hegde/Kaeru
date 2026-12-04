# Kaeru
Kaeru is an app that helps people plan a safe camping and hiking trip in a national park. It tells you when a sold-out campsite opens up, plans hikes that fit your fitness and the weather, checks if the plan is safe, and alerts your emergency contacts if you don't check in after your hike.

**New to Kaeru (for example, grading it)?** Open the live app at
**https://kaeru-gykv.onrender.com**, then follow the [Quick tour](#quick-tour-for-a-grader-about-10-minutes)
to try every step of a trip. To run it on your own computer, see [How to run](#how-to-run).

## How to run

### Use the live site (nothing to install)
Kaeru is online at **https://kaeru-gykv.onrender.com**. Open it in any browser, create an
account and follow [How to use Kaeru](#how-to-use-kaeru) below. How it is put online is in
[`docs/DEPLOY.md`](docs/DEPLOY.md).

### Run it on your own computer (Docker, recommended)
You need [Git](https://git-scm.com/downloads) and
[Docker Desktop](https://www.docker.com/products/docker-desktop/) (open Docker Desktop and wait
until it says it is running).

1. Get the code:
   ```bash
   git clone https://github.com/vidhu-hegde/Kaeru.git
   cd Kaeru
   ```
2. Make your settings file. It is never committed (`.gitignore` blocks it):
   ```bash
   cp .env.example .env        # Windows (PowerShell): copy .env.example .env
   ```
3. Open `.env` and set these for a local run:
   - `COOKIE_SECURE=false` (needed: your computer uses plain `http`, so a secure sign-in cookie
     would not stick and you could not stay signed in).
   - The rest can stay empty. Kaeru still works with no keys: fake weather
     (`CONDITIONS_SOURCE=stub`), the Reader's backup rules instead of Claude, and alerts written to
     the log instead of sent. Add keys only for the parts you want live (table below).
4. Start everything with one command:
   ```bash
   docker compose up --build
   ```
   The first build takes a few minutes. It is ready when the log shows
   `You can now view your Streamlit app`.
5. Open **http://localhost:8501** in your browser.
6. To stop, press `Ctrl+C` in the terminal. `docker compose down` removes the containers; add
   `-v` (`docker compose down -v`) to also wipe the local database and start fresh.

Docker starts three parts: the database (Postgres, only reachable from your computer on port
`5433`), the API on http://localhost:8000 (health check: http://localhost:8000/health) and the
screens on http://localhost:8501. The screens only talk to the API, never to the database or the
agents.

**Keys** (all optional for a local run; get your own, and never commit or share a real value):

| Setting in `.env` | What it turns on | Where to get it |
|---|---|---|
| `NPS_API_KEY` | Live park alerts and closures (needed with `CONDITIONS_SOURCE=live`) | [nps.gov developer](https://www.nps.gov/subjects/developer/get-started.htm) |
| `CONDITIONS_SOURCE=live` | Real National Weather Service forecast (only about 7 days ahead) | No key needed for the weather itself |
| `ANTHROPIC_API_KEY` | The Reader and alert wording use Claude instead of backup rules | [console.anthropic.com](https://console.anthropic.com/) |
| `SMTP_*` (all five) | Real alert emails (a Gmail address with an app password works) | Your email provider |
| `RIDB_API_KEY`, `ORS_API_KEY` | Only for rebuilding the data files in `scripts/` | [ridb.recreation.gov](https://ridb.recreation.gov/), [openrouteservice.org](https://openrouteservice.org/) |

After changing `.env`, stop with `Ctrl+C` and run `docker compose up --build` again.

### Run it without Docker
Python 3.13, from the repo root, in two terminals (the API keeps data in memory, so it is lost on
restart):

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload                                # terminal 1: the API
streamlit run app/web/streamlit_app.py                       # terminal 2: the screens, http://localhost:8501
```

### If something goes wrong
- **Port already in use** (`8000`, `8501` or `5433`): another program or an old run is using it.
  Run `docker compose down`, or close the other program, then start again.
- **Signed in but sent back to the sign-in page** on your own computer: set
  `COOKIE_SECURE=false` in `.env` and restart.
- **"Data may be out of date" on every trip:** `CONDITIONS_SOURCE=live` without an
  `NPS_API_KEY`. Add the key or set `CONDITIONS_SOURCE=stub`.
- **No campsite alert:** the demo opening fires once per start of the app (see
  `docs/DEPLOY.md`). Make the trip watch first, then restart; the alert comes about 10 minutes later.
- **Emails land in Spam:** check the Spam folder the first time.
- **After "Yes, I have a booking" there is no box to paste the email:** go back, answer **No**
  to the booking question, then paste the email on the Watching page.

## How to use Kaeru
### Quick tour for a grader (about 10 minutes)
This shows every agent in order without waiting for a real campsite to open up. Use made-up names,
emails and phone numbers.

1. Open the live site (or http://localhost:8501) and tap **Create an account**: a first name, an
   email and a password of at least 10 characters.
2. **Fill in your profile:** how often you hike, your fitness, your longest recent hike and one
   emergency contact. Phone numbers are only shown masked (for example `***-**23`).
3. On **My trips**, tap **Plan a new trip**. The **Intake** agent asks one question at a time:
   - Park: **Yosemite**.
   - Do you already have a campsite? Answer **No** (this is the path that shows the paste box).
   - Campground to watch: **Upper Pines**.
   - Dates: on the calendar tap **today**, then a day 1 or 2 days later, then **Use these dates**.
     (A hike can only be started on its own day, so the trip must include today.)
   - Answer the fitness and emergency-contact questions, check the review screen (each answer
     has **Change**) and save.
4. The trip shows **Watching**: the **Availability Monitor** is watching Recreation.gov for a
   cancellation. Kaeru never books or pays; the hiker books on Recreation.gov.
5. Scroll to **Paste your booking email**. Open
   [`docs/sample_booking_email.txt`](docs/sample_booking_email.txt), change the **Arrival** and
   **Departure** lines to the dates you picked, copy the whole email, paste it and tap
   **Read my booking**. It is a made-up email; to see the prompt-injection defence, also try one
   from [`eval/injection_emails/`](eval/injection_emails/) (the hidden instructions are ignored).
6. **Check what Kaeru read.** The **Reader** agent shows each detail (campground, dates, site,
   people, confirmation number) next to the exact line of the email it came from. Tick all six,
   then tap **These are right, plan my trip**. Nothing is planned until all six are ticked.
7. **Read the plan.** **Conditions**, the **Trip Planner**, the **Safety Checker** and the
   **Reviewer** run in turn. Each day has 1 to 3 hikes with distance, climb, time, hazards, a
   turn-around time and a packing list. Open **Safety checks** to see every rule the plan passed.
   Times and distances come from code, never from the AI.
8. **Go hiking.** Under **Going on a hike?** tap **Start hike** on one of today's hikes. Kaeru
   shows the time to be back by (the **Check-in Monitor**). Open **Running late? Change your return time** to move it,
   so the contact isn't alerted by mistake.
9. Tap **I'm back** ("Welcome back!"). If the hiker doesn't check in by the return time plus a
   grace period, the **Notifier** emails the emergency contact. Kaeru never contacts rescue
   services.
10. On **My trips**, tap **I'm home: finish the trip**. This deletes the trip's location data.

### The campsite alert
On the live site the Availability Monitor replays saved Recreation.gov answers with one made-up
cancellation (site 100, Upper Pines), and emails the hiker a booking link when it appears (it may
land in Spam). The demo cancellation has fixed dates and fires once per start of the app, so it is
shown in our class demo rather than in the quick tour. Details: [`docs/DEPLOY.md`](docs/DEPLOY.md).

## Architecture
The Orchestrator only routes: it looks at a trip's status and decides which agent works next. It
never plans, reads an email or talks to the user. The web screens never touch the database or the
agents directly.

```mermaid
flowchart TB
    user([User]) --> web["<b>Web app</b><br/>Streamlit screens + FastAPI"]
    web --> orch["<b>Orchestrator</b><br/>routes by trip status, never plans"]

    subgraph pipeline["Agents, in trip order"]
        direction LR
        a1[Intake] --> a2[Reader] --> a3[Conditions] --> a4[Planner] --> a5[Safety] --> a6[Reviewer]
    end
    orch --> pipeline

    subgraph timers["Timers, outside the graph"]
        direction LR
        mon["Availability Monitor"]
        chk["Check-in Monitor"]
    end
    timers -- "events" --> orch

    orch --> notifier["<b>Notifier</b><br/>quiet hours, never alert twice"]
    chk --> notifier
    notifier --> email["Email (SMTP)"]
    email --> people(["User and<br/>emergency contacts"])

    orch --> db[("Postgres<br/>trips, accounts, sent log")]
    pipeline --> tools["<b>Tools</b><br/>all numbers come from code"]
    tools --> data["NPS, NWS weather,<br/>driving times"]
    mon --> rec["Recreation.gov<br/>saved answers, replayed"]
    a2 & notifier & chk --> llm["<b>LLM runner</b><br/>words only, never numbers"]
```

- **Numbers come from code.** Times, distances, elevation, daylight and weather scores come from
  the tools in `tools/`. The LLM reads booking emails and writes words; it never produces a number.
- **Safety decides.** Fixed rules in `agents/safety` decide pass or flag; the LLM only explains.
- **Events.** The Availability Monitor and the Check-in Monitor run on timers and send typed
  events (`orchestrator/events.py`). Each event is applied once, and an event about an old plan is
  ignored.
- **Bounded loops.** Safety and the Reviewer may each send a plan back at most 3 times; then the user
  is told what is unresolved. A loop guard stops agents that pass work back and forth.
- **The late-hiker alert never waits** for the user, and quiet hours never apply to it.
- **The app never books, pays or contacts rescue services.** The booking link is built by code from IDs.

### Routing table
Generated from `orchestrator/routing.py` (run `python -m orchestrator --write-readme` after a change).
Allowed status changes are in `orchestrator/status.py`.

<!-- routing-table:start (generated by python -m orchestrator) -->
| Trip status | Next agent | How | Notes |
|---|---|---|---|
| `intake` | `intake` | orchestrated | Asks the user one question at a time. |
| `watching` | `availability_monitor` | event | Runs on a timer outside the graph; an opening arrives as an OpeningFound event. |
| `opening_found` | `notifier` | event | OpeningFound -> alert with a booking link. |
| `awaiting_booking` | - | wait | The user books on Recreation.gov themselves. |
| `reading_email` | `confirmation_reader` | orchestrated | Reads the pasted or forwarded email into a draft Reservation. |
| `awaiting_confirmation` | - | human | Human approval: the user confirms every field before any planning starts. |
| `confirmed` | `conditions` | orchestrated | Collects weather, alerts and daylight. |
| `planning` | `trip_planner` | orchestrated | Drafts 1-3 hikes per day. |
| `safety_check` | `safety_checker` | orchestrated | Fixed rules decide pass or flag. A flag goes back to the Planner. |
| `review` | `reviewer` | orchestrated | May send the plan back at most 3 times, then the user is told what is unresolved. |
| `plan_ready` | - | wait | Approved plan; waits for the user to start a hike. |
| `hike_active` | `checkin_monitor` | event | Server timer runs the check-in; HikeStarted starts it. |
| `overdue` | `checkin_monitor` | event | Alerts emergency contacts after the grace period. Never waits for the user. |
| `escalated` | - | human | Stopped: the user decides what happens next. |
| `completed` | - | end | Trip data is deleted after the trip. |
| `cancelled` | - | end | Trip data is deleted. |
<!-- routing-table:end -->

## Tests and evaluation
No keys and no network needed:

```bash
python -m eval.run_all                    # every test set, one results table (also eval/results/latest.md)
python -m eval.run_all --only safety      # one set: tests safety offroute checkin orchestration injection booking planner monitor
python -m pytest -m "not live"            # the offline test suite
python -m orchestrator.demo               # one trip end to end on stub agents (--storm, --loop for the loops)
```

A test set whose code is missing shows as `NOT READY`; it is never counted as a pass.

## Repo layout
| Folder | What is in it | Owner |
|---|---|---|
| `orchestrator/` | Trip statuses, routing, planning graph, events, loop guard | Vidhatri |
| `llm/` | The one runner every LLM call goes through | Vidhatri |
| `eval/` | Test sets and `python -m eval.run_all` | Vidhatri (each set: its owner) |
| `agents/` | Intake, Reader, Planner (Sahana); Safety, Reviewer, Check-in (Supriya); Conditions (Hussain) | Agent owners |
| `schemas/` | Shared data formats, with JSON Schema export | Francesca |
| `monitor/`, `notifier/` | Availability Monitor and alerts | Francesca |
| `tools/`, `scripts/`, `data/` | MCP tool server, data scripts, raw and cleaned data with sources | Hussain |
| `app/`, `db/` | Web API, screens, database setup | Rodrigo, Vidhatri (API) |
| `prompts/` | Every LLM prompt, as a versioned file | Prompt owners |
| `docs/` | Deployment, API, contracts, decision records, AI use log | Everyone |
| `tests/` | One folder per owner | Everyone |

More detail: [`docs/DEPLOY.md`](docs/DEPLOY.md) (putting it online), [`docs/api.md`](docs/api.md)
(endpoints), [`docs/contracts.md`](docs/contracts.md) (data formats),
[`docs/decisions/`](docs/decisions/) (design decisions),
[`agents/safety/RULES.md`](agents/safety/RULES.md) (safety rules and thresholds) and
[`docs/AI_USE.md`](docs/AI_USE.md) (how we used AI tools).

## Data sources and credits
- Campgrounds and campsites: [RIDB / Recreation.gov](https://ridb.recreation.gov/) and the [NPS API](https://www.nps.gov/subjects/developer/).
- Trail routes: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, available under the Open Database License (ODbL 1.0), routed with [OpenRouteService](https://openrouteservice.org/); driving times from OpenRouteService, with [OSRM](https://project-osrm.org/) for the Glacier Point Road trailheads.
- Tide times for the Bar Island crossing: [NOAA Tides and Currents](https://tidesandcurrents.noaa.gov/) predictions, station 8413320 (Bar Harbor).
- Sun times: calculated with the NOAA solar position method, checked against the [US Naval Observatory](https://aa.usno.navy.mil/data/RS_OneDay).
- Elevation: [USGS 3D Elevation Program](https://www.usgs.gov/3d-elevation-program) (public domain).
- Weather and weather alerts: [National Weather Service API](https://www.weather.gov/documentation/services-web-api) (public domain).
- Typical weather by month: NOAA 1991–2020 climate normals, via [ACIS](https://www.rcc-acis.org/) (NOAA Regional Climate Centers).
- Park alerts and closures: [NPS API](https://www.nps.gov/subjects/developer/) alerts.
- Hike descriptions, hazards and seasons: National Park Service pages for Yosemite and Acadia (links in `data/manual/trails.json`).
