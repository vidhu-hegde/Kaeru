# Shared data formats — changelog

Rule (CLAUDE.md): any change to a format needs a PR approved by the contracts owner and the
affected owners, a bump of `SCHEMA_VERSION` in `schemas/base.py`, a re-run of
`python -m schemas.export`, and a line here. Newest first.

## 2.2.0 — 2026-11-15
Asked for on PR #45 (Supriya: wind gusts) and PR #48 (Sahana: gear list). Old 2.1.0 data is
rejected (`schema_version` changed), so re-create examples with `"schema_version": "2.2.0"`.
- **`HourlyWeather.gust_mph`** (optional, default `None`, `>= 0`): the strongest gust that hour,
  from NWS `windGust`. Leave it empty when NWS has no value; never write 0 (that reads as calm).
  A gust below `wind_mph` is rejected as a data mistake (usually a units mix-up).
- **`HikeDay.gear`** (optional, default `()`, at most 40 items, each non-empty): what to pack that
  day, in plain words, made by code from the Ten Essentials and the day's weather and trails.
  Not part of the Orchestrator's plan fingerprint, so a plan that differs only in gear is not a
  "different plan" for the loop guard.

## 2.1.0 — 2026-11-12
Asked for in issues #19, #32 and #33. Old 2.0.0 data is rejected (`schema_version` changed), so
re-create examples with `"schema_version": "2.1.0"`.
- **Hourly weather:** new `HourlyWeather` (`time`, `temp_f`, `precip_chance_pct`,
  `thunder_chance_pct`, `wind_mph`) and `Conditions.hourly`. Hours must be on the hour, in order,
  on the Conditions date, and `hourly` must be empty when `forecast_available` is False. When it is
  not empty, `field_provenance["hourly"]` is required (one source for all hours). Empty is allowed:
  Safety must then flag the day instead of guessing.
- **New format `ConfirmationResult`** (Confirmation Reader output): `trip_id`, `status` (`ok` /
  `ask_user` / `not_a_reservation` / `unsupported_campground`), `fields` (the six Reservation
  fields, each optional), `source_text` (email text for every field found, nothing else), `missing`,
  `message`. Added `trip_id` to what #33 asked for, to match the one-ID rule. 13 formats.
- **Alert kinds:** `checkin_reminder`, `all_clear`, `off_route_warning` added to `campsite_opening`
  and `late_hiker`. `Alert.bypasses_quiet_hours` is True for every kind except `campsite_opening`.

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
- Hourly weather was left for 2.1.0.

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
