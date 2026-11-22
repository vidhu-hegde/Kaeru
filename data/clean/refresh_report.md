# Weekly data refresh report

Refreshed 2026-11-22 16:31 UTC by `python scripts/refresh_data.py`. Compares the tables before and
after downloading RIDB and NPS again. Columns that change every download (fetched_at, source_url) are ignored.

## Summary

- Campgrounds changed: 1 (added 0, removed 0)
- Campsites added: 0, removed: 0, changed: 16
- Peak seasons added: 0, removed: 0, changed: 0

## Campgrounds

| Campground | Field | Before | After |
|---|---|---|---|
| 232447 | closed_from | 2026-11-18 | 2027-11-18 |
| 232447 | closed_to | 2026-11-20 | 2027-11-20 |

## Other campsite changes (16 sites)

| Campsite ID | Field | Before | After |
|---|---|---|---|
| 579 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer; VEHI… |
| 580 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer; VEHI… |
| 582 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer; VEHI… |
| 583 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; SMALL TENT; Tent; T… | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; SMALL TENT; Tent; T… |
| 584 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer; VEHI… |
| 585 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … |
| 586 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; SMALL TENT; Trailer… |
| 587 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer; VEHI… |
| 588 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … |
| 589 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Tent; Trailer; VEHI… |
| 591 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … |
| 591 | site_access |  | Drive-In |
| 592 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … |
| 593 | allowed_equipment | CARAVAN/CAMPER VAN; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; RV; SMALL TEN… | CARAVAN/CAMPER VAN; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; RV; SMALL TEN… |
| 594 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … |
| 595 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Trailer | CARAVAN/CAMPER VAN; FIFTH WHEEL; PICKUP CAMPER; POP UP; RV; Trailer; VEHICLE |
| 596 | allowed_equipment | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … | CARAVAN/CAMPER VAN; FIFTH WHEEL; LARGE TENT OVER 9X12`; PICKUP CAMPER; POP UP; … |

## After this refresh

- Restart the app, or call `agents.intake.data.refresh()` and `agents.reader.checks.refresh()`, so they read the new tables.
- The Postgres database does NOT pick this up by itself: `db/init/` only runs on a fresh volume, so run `docker compose down -v` then `docker compose up` to reload `data/clean/` (Rodrigo, #75). The agents read the CSV files directly.

## Campground closures (every announced closure)

| Closure | Change | Details |
|---|---|---|
| Upper Pines 2027-11-18 | announced | November Storm Closure: 2027-11-18 to 2027-11-20 |
