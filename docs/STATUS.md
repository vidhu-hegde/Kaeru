# Status

One line per phase per workstream: date, phase, state, evidence.

## Monitor and alerts (Francesca)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 0 Setup | done | `.venv` on Python 3.13; packages added to requirements.txt; `python -m pytest tests/francesca -q` green |

## App and DevOps (Rodrigo)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-12 | 0 Setup (requirements, .env.example, .gitignore, .gitattributes, Dockerfile on Python 3.13) | ready for review (PR #16) | `python -m pytest tests/rodrigo -q` green; full offline suite green after merging main; ruff clean |
| 2026-11-12 | 1 Postgres in Docker Compose | ready for review (PR #16) | `docker compose up --build` starts Postgres 16 + app; `db/init/` loads data/clean (4 campgrounds, 841 campsites, 116 sources), also tested with the new campground columns from PR #8; `/health` reports the database |
