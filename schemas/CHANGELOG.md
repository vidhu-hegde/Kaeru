# Shared data formats — changelog

Rule (CLAUDE.md): any change to a format needs a PR approved by the contracts owner and the
affected owners, a bump of `SCHEMA_VERSION` in `schemas/base.py`, a re-run of
`python -m schemas.export`, and a line here. Newest first.

## 2.0.0 — 2026-11-11
Changes from the review of PR #4 (Vidhatri: Orchestrator; Hussain: Conditions). Nothing had been
merged on 1.0.0, but IDs were renamed, so this is a major version.
- **One ID set (breaking):** `trip_id` ties a trip together. `Reservation` now has `trip_id`;
  `SafetyResult.plan_id` is renamed `trip_id`. A plan is identified by `trip_id` + `revision`.
- **Plan revisions:** `HikePlan.revision` (starts at 1) and `SafetyResult.plan_revision`, so a
  safety check or review is tied to one version of the plan.
- **New format `ReviewResult`:** `trip_id`, `plan_revision`, `verdict` (`approved` / `send_back` /
  `escalate`), `reason` (required unless approved), `round_number`. A plan can be sent back at
  most 3 times (`MAX_SEND_BACKS`); after that the verdict must be `escalate`.
- **New event types:** `ReservationConfirmed` (Reservation), `HikeStarted` (CheckIn), and
  `PlanReviewed` (ReviewResult). 8 types in total.
- **Conditions:** `forecast_available`; when False the four weather values are None (the NWS
  forecast reaches about 7 days), and only the sun times and alerts need a source.
  `Closure.campground_id` added next to `trail_id`.
- **Trail IDs** (`Hike.trail_id`, `Closure.trail_id`) must look like `yose-mist-vernal` or
  `acad-precipice`.
- `tzdata` added to requirements (Windows has no timezone data).
- **Watch (Sahana's questions, O9):** `trip_id` (optional; set when the user starts a trip from
  the watch), `filters.equipment` (matches if the site allows ANY listed value, compared exactly as
  written in `campsites.csv`) and `filters.vehicle_length_ft` (site max length must be at least this).
- **New formats `UserProfile` and `Contact` (O6):** profile = experience, fitness level and recent
  hike stats (Planner and Safety read it). Contact = name, US phone (+1XXXXXXXXXX) and/or email
  (Notifier and Check-in Monitor read it). Kept apart so the Planner never sees phone numbers.
  12 formats in total.
- **Event payload states (Vidhatri's review):** `ReservationConfirmed` needs a fully confirmed
  Reservation; `HikeStarted` needs a CheckIn with status `pending`; `CheckInOverdue` needs `overdue`.
- **Not done yet:** hourly weather in Conditions (waiting for the Safety owner's answer on rule D2).

## 1.0.0 — 2026-11-11 (reviewed, never merged)
First version. Nine formats: Watch, Opening, Reservation, Conditions, HikePlan, SafetyResult,
CheckIn, Alert, Event.
- Every format is frozen, rejects unknown fields, requires `schema_version` and `provenance`
  (`source`, `fetched_at`), and rejects datetimes without a timezone.
- Campgrounds are limited to the four we cover (232447, 232449, 232508, 234674).
- Conditions carries a source and `fetched_at` for EVERY value (`field_provenance`, one entry per
  value, enforced) and a `closures` list (campground, road, trail; each with its own source and
  time). Added before 1.0.0 was shared, at Hussain's request, so the version did not change.
- Event types in this version: OpeningFound, CheckInOverdue, AlertSent, PlanProposed, SafetyChecked.
