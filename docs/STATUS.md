# Status

One line per phase per workstream: date, phase, state, evidence.

## Monitor and alerts (Francesca)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 0 Setup | done | `.venv` on Python 3.13; packages added to requirements.txt; `python -m pytest tests/francesca -q` green |
| 2026-11-11 | 1 Shared data formats | ready for review (not committed) | `pytest tests/francesca/contract -q` → 115 passed; `python -m schemas.export` → 9 files in `schemas/json/`; full offline suite 117 passed; ruff clean |
| 2026-11-11 | 1b Conditions: source per value + closures (Hussain's request) | ready for review (not committed) | `pytest tests/francesca/contract -q` → 126 passed; full offline suite 128 passed; ruff clean; closure fields may change after Hussain answers |
| 2026-11-11 | 1c Review fixes on PR #4 (Vidhatri, Hussain) | ready for review (not committed) | `pytest tests/francesca/contract -q` and full suite green (see commit); schema 2.0.0: trip_id everywhere, revision, ReviewResult, 3 new events, forecast_available, closure campground_id, trail-ID pattern, tzdata; hourly weather and Python version still open |
| 2026-11-12 | 1d Intake needs (Sahana, PR #5): Watch.trip_id + equipment/vehicle length, UserProfile, Contact | committed on feat/contracts | `pytest -m "not live"` → 208 passed; ruff clean; 12 schema files; same unreleased 2.0.0 |
| 2026-11-12 | 1e Review round 3 on PR #4 (Vidhatri): event payload states, merged main | committed on feat/contracts | `pytest -m "not live"` → 368 passed, 1 failing = Reviewer test fixed by #26; ruff clean |
| 2026-11-12 | 1f Schema 2.1.0 (issues #19, #32, #33): hourly weather, ConfirmationResult, Alert kinds | ready for review on feat/contracts-2-1 | `pytest -m "not live"` → 585 passed, 1 failing = Reviewer test fixed by #26; ruff clean; 13 schema files |

## Data and tools (Hussain)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 1 API keys | done | RIDB, NPS and OpenRouteService keys in `.env` (not committed); listed in `.env.example` |
| 2026-11-11 | 2 Campground data | done | #2 merged: 4 campgrounds, 841 campsites, `data/clean/data_quality.md` |
| 2026-11-12 | 3 Clean data and gaps | done | #2 and #8 merged: NPS fees, booking links, closures, stay limits with 2027 peak dates; `sources.csv` |
| 2026-11-12 | 5 30 curated trails | done | #7 and #8 merged: `trails.csv`, `trails.geojson`, `trails_quality.md`; `python -m pytest tests/hussain` green (52) |
| 2026-11-12 | 6 MCP tools spec and placeholders | in review | spec #17 (`tools/TOOLS.md`); placeholders #25, `python -m pytest -m "not live"` green (152) on Python 3.13 |
| 2026-11-12 | 4 Campground IDs with Monitor | waiting | needs Francesca's availability check |
