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
