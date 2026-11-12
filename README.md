# TrailMate
TrailMate is an app that helps people plan a safe camping and hiking trip in a national park. It tells you when a sold-out campsite opens up, plans hikes that fit your fitness and the weather, checks if the plan is safe, and alerts your emergency contacts if you don't check in after your hike.

## Repo layout
| Folder | What goes here | Owner |
|---|---|---|
| `orchestrator/` | Graph, routing, review loop, loop guard | Vidhatri |
| `agents/` | One module per agent (10 stubs first) | Agent owners |
| `schemas/` | Shared data formats: Watch, Opening, Reservation, Conditions, HikePlan, SafetyResult, CheckIn, Alert | Francesca |
| `tools/` | MCP server and math tools | Hussain |
| `scripts/` | Data download and build scripts | Hussain |
| `data/raw/` | Downloads from APIs (never edit by hand) | Hussain |
| `data/clean/` | Our cleaned tables | Hussain |
| `data/manual/` | Values copied by hand from park websites, with sources | Hussain |
| `app/` | Web app and API | Rodrigo |
| `tests/` | One subfolder per owner, plus the test harness | Everyone |

## Rules
- API keys go in `.env` (see `.env.example`), never in the repo.
- Work on your own branch and open a pull request into `main`. Do not push directly to `main`.

## Data sources and credits
- Campgrounds and campsites: [RIDB / Recreation.gov](https://ridb.recreation.gov/) and the [NPS API](https://www.nps.gov/subjects/developer/).
- Trail routes: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, available under the Open Database License (ODbL 1.0), routed with [OpenRouteService](https://openrouteservice.org/).
- Elevation: [USGS 3D Elevation Program](https://www.usgs.gov/3d-elevation-program) (public domain).
- Hike descriptions, hazards and seasons: National Park Service pages for Yosemite and Acadia (links in `data/manual/trails.json`).

## Routing table
_To be added (Nov 17)._

## How to run
_To be added (Dec 1)._
