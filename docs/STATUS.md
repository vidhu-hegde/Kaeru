# Status

One line per phase per workstream: date, phase, state, evidence.

## Monitor and alerts (Francesca)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 0 Setup | done | `.venv` on Python 3.13; packages added to requirements.txt; `python -m pytest tests/francesca -q` green |
| 2026-11-11 | 1 Shared data formats | ready for review (not committed) | `pytest tests/francesca/contract -q` → 115 passed; `python -m schemas.export` → 9 files in `schemas/json/`; full offline suite 117 passed; ruff clean |
| 2026-11-11 | 1b Conditions: source per value + closures (Hussain's request) | ready for review (not committed) | `pytest tests/francesca/contract -q` → 126 passed; full offline suite 128 passed; ruff clean; closure fields may change after Hussain answers |
