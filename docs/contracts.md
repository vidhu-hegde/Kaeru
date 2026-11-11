# Shared data formats (contracts)

Code: `schemas/` (Pydantic). JSON Schema files for non-Python readers: `schemas/json/`
(regenerate with `python -m schemas.export`). Examples that validate: `tests/francesca/fixtures/contracts/`.
Change rules and version history: `schemas/CHANGELOG.md`. Current version: **1.0.0**.

**Rules for every format:** it cannot be edited after creation; unknown fields are errors; it carries
`schema_version` and `provenance` (`source` + `fetched_at`); every datetime has a timezone.

| Format | What it is | Written by | Read by |
|---|---|---|---|
| **Watch** | "Tell me when a site matching these dates/filters opens." Has a nickname, campgrounds, dates, min nights, filters, a contact ID and optional quiet hours. | App (user creates it) | Availability Monitor; Notifier (nickname and quiet hours only) |
| **Opening** | One campsite that just became free for dates matching a Watch. Its `opening_id` is the dedupe key. No link inside: code builds it. | Availability Monitor | Orchestrator, Notifier |
| **Reservation** | What was read from the user's booking email, plus which fields the user has confirmed. Planning starts only when all are confirmed. | Intake agent | Planner, Safety, Check-in timer |
| **Conditions** | Weather, daylight and closures (campground, road, trail) for one park and day. Every value has its own source and time (`field_provenance`); every closure has its own too. | Weather and closure tools | Planner, Safety |
| **HikePlan** | 1–3 hikes per day with distance, climb, times. Numbers come from tools. | Planner | Safety, Reviewer, app |
| **SafetyResult** | Pass or flag from the fixed safety rules, the numbers used, and a plain-words explanation (the only LLM-written part). | Safety agent | Reviewer, Orchestrator, app |
| **CheckIn** | "Be back by this time; check in." Tracks pending / checked in / overdue / escalated. | Check-in timer | Orchestrator, Notifier |
| **Alert** | One message to one person on one channel (SMS, email, console), with the idempotency key that stops duplicates. | Notifier | Sent-alert log, app |
| **Event** | Envelope for agent-to-agent messages. `type` says what happened; `payload` is the matching format. | Any agent or scheduled job | Orchestrator (routes by `type`) |

**Event types (v1.0.0):** `OpeningFound` → Opening · `CheckInOverdue` → CheckIn · `AlertSent` → Alert ·
`PlanProposed` → HikePlan · `SafetyChecked` → SafetyResult. A type must carry its own payload format.

**Owners to review in the Phase 1 PR:** Conditions, HikePlan, SafetyResult, CheckIn and Reservation
were drafted from the project spec; the people who write them should check the fields.
