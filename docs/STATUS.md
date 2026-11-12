# Status

One line per phase per workstream: date, phase, state, evidence.

## Monitor and alerts (Francesca)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 0 Setup | done | `.venv` on Python 3.13; packages added to requirements.txt; `python -m pytest tests/francesca -q` green |

## Data and tools (Hussain)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 1 API keys | done | RIDB, NPS and OpenRouteService keys in `.env` (not committed); listed in `.env.example` |
| 2026-11-11 | 2 Campground data | done | #2 merged: 4 campgrounds, 841 campsites, `data/clean/data_quality.md` |
| 2026-11-12 | 3 Clean data and gaps | done | #2 and #8 merged: NPS fees, booking links, closures, stay limits with 2027 peak dates; `sources.csv` |
| 2026-11-12 | 5 30 curated trails | done | #7 and #8 merged: `trails.csv`, `trails.geojson`, `trails_quality.md`; `python -m pytest tests/hussain` green (52) |
| 2026-11-12 | 6 MCP server with stub tools | done (server in review) | spec #17 and placeholders #25 merged; real trail data in placeholders #30; MCP server `python -m tools.server` with stdio test |
| 2026-11-12 | 4 Campground IDs with Monitor | waiting | needs Francesca's availability check |
