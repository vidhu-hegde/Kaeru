# Shared data formats — changelog

Rule (CLAUDE.md): any change to a format needs a PR approved by the contracts owner and the
affected owners, a bump of `SCHEMA_VERSION` in `schemas/base.py`, a re-run of
`python -m schemas.export`, and a line here. Newest first.

## 1.0.0 — 2026-11-11
First version. Nine formats: Watch, Opening, Reservation, Conditions, HikePlan, SafetyResult,
CheckIn, Alert, Event.
- Every format is frozen, rejects unknown fields, requires `schema_version` and `provenance`
  (`source`, `fetched_at`), and rejects datetimes without a timezone.
- Campgrounds are limited to the four we cover (232447, 232449, 232508, 234674).
- Event types in this version: OpeningFound, CheckInOverdue, AlertSent, PlanProposed, SafetyChecked.
