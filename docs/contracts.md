# Shared data formats (contracts)

Code: `schemas/` (Pydantic). JSON Schema files for non-Python readers: `schemas/json/`
(regenerate with `python -m schemas.export`). Examples that validate: `tests/francesca/fixtures/contracts/`.
Change rules and version history: `schemas/CHANGELOG.md`. Current version: **2.2.0**.

**IDs:** `trip_id` ties a trip together (Watch once a trip starts, Reservation, HikePlan, SafetyResult, ReviewResult, CheckIn).
A plan version is `trip_id` + `revision`. Trails use IDs like `yose-mist-vernal`.

**Rules for every format:** it cannot be edited after creation; unknown fields are errors; it carries
`schema_version` and `provenance` (`source` + `fetched_at`); every datetime has a timezone.

| Format | What it is | Written by | Read by |
|---|---|---|---|
| **Watch** | "Tell me when a site matching these dates/filters opens." Has a nickname, campgrounds, dates, min nights, filters, a contact ID, optional equipment and vehicle-length filters, an optional `trip_id` and optional quiet hours. | App (user creates it) | Availability Monitor; Notifier (nickname and quiet hours only) |
| **Opening** | One campsite that just became free for dates matching a Watch. Its `opening_id` is the dedupe key. `first_seen_at` is set once, when the opening appears, and never changes while it stays open; the Orchestrator builds the `OpeningFound` event id from `opening_id` + `first_seen_at`. A site that is taken and later reopens gets a new `first_seen_at`, so it alerts again. No link inside: code builds it. | Availability Monitor | Orchestrator, Notifier |
| **Reservation** | What was read from the user's booking email, plus which fields the user has confirmed. Planning starts only when all are confirmed. | Intake agent | Planner, Safety, Check-in timer |
| **Conditions** | Weather, daylight and closures (campground, road, trail) for one park and day. Every value has its own source and time (`field_provenance`); every closure has its own too. Beyond the ~7-day forecast, `forecast_available` is False and the weather values and `hourly` are empty. `hourly` has one entry per hour (temperature, rain, thunder, wind, and an optional gust that stays empty when NWS has none) for the storm, heat and wind rules. | Conditions agent | Planner, Safety |
| **HikePlan** | 1–3 hikes per day with distance, climb, times, and an optional gear list per day (words made by code, no amounts). Numbers come from tools. | Planner | Safety, Reviewer, app |
| **SafetyResult** | Pass or flag from the fixed safety rules, the numbers used, and a plain-words explanation (the only LLM-written part). Says which plan revision it checked. | Safety agent | Reviewer, Orchestrator, app |
| **ReviewResult** | The Reviewer's verdict on one plan revision: approved, send back with a reason, or escalate. A plan can be sent back at most 3 times. | Reviewer | Orchestrator, app |
| **ConfirmationResult** | What the Confirmation Reader found in a booking email: `ok`, `ask_user` (some fields missing), `not_a_reservation` or `unsupported_campground`. Every field found comes with the email text it was read from; nothing is guessed. | Confirmation Reader | Orchestrator, Intake, app |
| **UserProfile** | The hiker: experience, fitness level, recent longest hike and climb. No contact details. | Intake agent | Planner, Safety |
| **Contact** | A person we can reach: name, US phone and/or email, role (`self` gets campsite alerts, `emergency` gets late-hiker alerts). | Intake agent | Notifier, Check-in Monitor |
| **CheckIn** | "Be back by this time; check in." Tracks pending / checked in / overdue / escalated. | Check-in timer | Orchestrator, Notifier |
| **Alert** | One message to one person on one channel (SMS, email, console), with the idempotency key that stops duplicates. Kinds: `campsite_opening` (waits out quiet hours) and the safety kinds `late_hiker`, `checkin_reminder`, `all_clear`, `off_route_warning` (never held back). | Notifier | Sent-alert log, app |
| **Event** | Envelope for agent-to-agent messages. `type` says what happened; `payload` is the matching format. | Any agent or scheduled job | Orchestrator (routes by `type`) |

**Event types (v2.2.0):** `OpeningFound` → Opening · `CheckInOverdue` → CheckIn · `AlertSent` → Alert ·
`PlanProposed` → HikePlan · `SafetyChecked` → SafetyResult · `ReservationConfirmed` → Reservation ·
`HikeStarted` → CheckIn · `PlanReviewed` → ReviewResult. A type must carry its own payload format, in the right state: `ReservationConfirmed` needs a fully confirmed Reservation, `HikeStarted` a `pending` CheckIn, `CheckInOverdue` an `overdue` one.

**Owners to review in the Phase 1 PR:** Conditions, HikePlan, SafetyResult, CheckIn and Reservation
were drafted from the project spec; the people who write them should check the fields.
