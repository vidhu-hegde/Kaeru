# Weekly data refresh report

Refreshed 2026-11-18 16:12 UTC by `python scripts/refresh_data.py`. Compares the tables before and
after downloading RIDB and NPS again. Columns that change every download (fetched_at, source_url) are ignored.

## Summary

- Campgrounds changed: 1 (added 0, removed 0)
- Campsites added: 0, removed: 0, changed: 1
- Peak seasons added: 0, removed: 0, changed: 0

## Check first: sites renamed, removed or with a new group size

The Confirmation Reader (`agents/reader/checks.py`) and Intake check booking emails
and group sizes against these.

| Campsite ID | Campground | Field | Before | After |
|---|---|---|---|---|
| 282 | 232447 | reservable | False | True |
| 282 | 232447 | site_type | MANAGEMENT | STANDARD NONELECTRIC |

## Campgrounds

| Campground | Field | Before | After |
|---|---|---|---|
| 232447 | closed_from |  | 2026-11-18 |
| 232447 | closed_to |  | 2026-11-20 |
| 232447 | sites_reservable_ridb | 235 | 236 |

## After this refresh

- Restart the app, or call `agents.intake.data.refresh()` and `agents.reader.checks.refresh()`, so they read the new tables.
- Rodrigo's database loads `data/clean/` at start-up (`db/init/`).
