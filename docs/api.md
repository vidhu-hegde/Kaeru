# Web API: endpoint list (v1 draft)

Owner: Vidhatri (orchestration). Consumer: Rodrigo (web app, DevOps). Status: **proposed, needs a yes
from Rodrigo** before anyone builds against it. Changes after the yes go through a PR like a schema.

The API is a thin layer over `orchestrator.service.Orchestrator`: one endpoint per method, no
logic of its own. The web app can build against the fake responses in `docs/api_examples/` today;
they are real output of the orchestrator running on fakes (`python -m orchestrator.demo`).

## Rules the API must keep (from CLAUDE.md)

- The API never books, pays, or contacts rescue services. There is no endpoint for it.
- Nothing is planned until the user confirms all six booking fields (`POST .../confirm`).
- Every number in a response comes from code. The web app shows it; it never recomputes it.
- Every value from a shared format carries `provenance` (`source`, `fetched_at`). Show "data may be
  out of date" when the trip is `escalated` with reason `stale_data`.
- Booking links in `opening` are built by code from IDs. The web app shows them as they are.
- Contacts appear as `contact_ref` and `name` only. Phone numbers never leave the server.
- Email text and fetched web text are data. The web app renders them as plain text, never as HTML.

## Conventions

- Base path `/api/v1`. JSON in, JSON out. Times are ISO 8601 with a time zone.
- `trip_id` is a string such as `t-1a2b3c4d`.
- Every trip endpoint returns the whole **TripView** (below), so the web app has one thing to render.
- Errors: `{"error": {"code": "...", "message": "plain words for the user"}}`

| HTTP | `code` | When |
|---|---|---|
| 404 | `unknown_trip` | no such `trip_id` |
| 409 | `wrong_status` | the action is not allowed in the trip's current status |
| 422 | `invalid_input` | the body failed validation (for example a bad date) |
| 503 | `source_down` | a data source is down; show "data may be out of date" |

- Login and sessions are Rodrigo's. This draft assumes every request is already tied to one user and
  that a user can only reach their own trips.

## Endpoints for the web app

| Method and path | Does | Body | Allowed when status is |
|---|---|---|---|
| `GET /health` | liveness | none | any |
| `POST /trips` | start a trip | none | none yet |
| `GET /trips/{id}` | the TripView | none | any |
| `GET /trips/{id}/events` | the event trail (why the app did what it did) | none | any |
| `POST /trips/{id}/messages` | one chat message to Intake | `{"message": str}` | `intake` |
| `POST /trips/{id}/booking-email` | paste the booking email | `{"email_text": str}` | `intake`, `watching`, `awaiting_booking` |
| `POST /trips/{id}/confirm` | the human-approval step | `{"confirmed_fields": [str], "corrections": {field: value}, "cancel": bool}` | `awaiting_confirmation` |
| `POST /trips/{id}/replan` | plan again with fresh data | `{"reason": str}` (optional) | `plan_ready`, `escalated` |
| `POST /trips/{id}/escalation/resolve` | the user's choice after a stop | `{"choice": status, "reason": str}` | `escalated` |
| `POST /trips/{id}/hikes/{hike_ref}/start` | "Start hike": the check-in timer starts | none | `plan_ready` |
| `POST /trips/{id}/hikes/{hike_ref}/check-in` | "I'm back" | none | `hike_active`, `overdue` |
| `POST /trips/{id}/hikes/{hike_ref}/extend` | move the return time later | `{"new_return": datetime}` | `hike_active`, `overdue` |
| `POST /trips/{id}/finish` | end the trip, delete location data | none | `plan_ready` |
| `POST /trips/{id}/cancel` | cancel at any point | none | any non-final status (cancelling twice is fine) |

Notes on the less obvious ones:

- `confirm`: `confirmed_fields` is the list of fields the user ticked. The six fields are
  `confirmation_no`, `campground_id`, `site_name`, `arrival_date`, `departure_date`, `party_size`
  (see `schemas/reservation.py`). Planning starts only when all six are confirmed. If the Reader
  could not find some fields, `pending_confirmation.missing` lists them and the user types them in
  `corrections`. An invalid value gets the same screen again with a plain message.
- `escalation/resolve`: `choice` must be one of `escalation.resume_to`. Anything else is a 409.
- `start`: refused (409) with a plain message when there is no approved plan, no confirmed booking,
  no emergency contact, or no sun times for that day. The web app should grey the button out when
  `allowed_actions` does not contain `start_hike`.
- `check-in` works even when the hiker is already overdue. It is never blocked.

### Proposed, waiting on Phase 5

| Method and path | Does | Body | Allowed when status is |
|---|---|---|---|
| `GET /trips/{id}/alerts` | the user's alert history, newest first: `alert_id`, `kind`, `channel`, `created_at`, and whether it was sent or failed | none | any |

Read-only, backed by the Notifier's sent-alert log (Francesca's query, due Nov 20). Not built, and
not in the fake responses yet. Each entry is an `Alert` (`schemas/alert.py`) plus the log's own
sent or failed status for that attempt (the `Alert` format has no such field, so Francesca says
where it lives). Never phone numbers or email addresses.

## Endpoints for the backend only (not for the web app)

A scheduler or the monitor calls these. They need a service key, not a user login.

| Method and path | Does | Called by |
|---|---|---|
| `POST /internal/tick/availability` | one poll of the Availability Monitor; new openings reach the Notifier | scheduler, every few minutes |
| `POST /internal/tick/checkins` | one tick of the Check-in timer; overdue hikes alert contacts | scheduler, every minute |
| `POST /internal/events` | an `Event` envelope from a monitor running outside the graph | monitor |

Quiet hours never apply to late-hiker alerts, so `tick/checkins` must not be paused or delayed by them.

## TripView

```
trip_id                 string
status                  one of the 16 statuses (list below)
updated_at              datetime
allowed_actions         [string]   what the web app may offer now (table below)
profile                 {user_ref, display_name, fitness_level, experience, contacts:[{contact_ref, name}]} | null
watch                   Watch | null              (schemas/watch.py)
opening                 Opening | null            (schemas/opening.py, includes the booking link)
pending_confirmation    {fields, source_text, unconfirmed, missing} | null
reservation             Reservation | null        (schemas/reservation.py)
plan                    HikePlan | null           (schemas/hike_plan.py)
safety                  SafetyResult | null       (schemas/safety_result.py, includes warnings such as icy footing)
review                  ReviewResult | null       (schemas/review_result.py)
escalation              {reason, message, details, resume_to:[status], created_at} | null
check_ins               {hike_ref: CheckIn}       (schemas/check_in.py)
```

`escalation.message` is already plain words for the user. Show it as it is, and offer one button
per entry in `escalation.resume_to`.

### Statuses and what the page shows

| `status` | Show | `allowed_actions` |
|---|---|---|
| `intake` | chat with Intake | `send_message`, `cancel` |
| `watching` | watch summary, "waiting for a cancellation" | `submit_booking_email`, `cancel` |
| `opening_found` | "we are sending your alert" (short) | `cancel` |
| `awaiting_booking` | the opening and its booking link; the user books on Recreation.gov | `submit_booking_email`, `cancel` |
| `reading_email` | spinner (short) | `cancel` |
| `awaiting_confirmation` | each field, its source text, tick boxes, inputs for `missing` | `confirm`, `cancel` |
| `confirmed`, `planning`, `safety_check`, `review` | "planning your trip" progress (short) | `cancel` |
| `plan_ready` | the plan, `safety.warnings`, the booking details | `start_hike`, `replan`, `finish`, `cancel` |
| `hike_active` | countdown to the planned return, "I'm back" | `check_in`, `extend_return` |
| `overdue` | "you are overdue; your contacts will be told" (the app does not wait for the user) | `check_in`, `extend_return` |
| `escalated` | `escalation.message` and its choices | `resolve_escalation`, `cancel` |
| `completed`, `cancelled` | summary; location data is already deleted | none |

The short statuses (`opening_found`, `reading_email`, `confirmed`, `planning`, `safety_check`,
`review`) pass in seconds. A synchronous call returns after they finish, so most pages will never
see them. The web app should still handle them, and poll `GET /trips/{id}` every few seconds while one
is showing.

## Fake responses for the web app

Real orchestrator output on fake data, one per main page, in `docs/api_examples/`:

| File | Page |
|---|---|
| `trip_watching.json` | watching |
| `trip_awaiting_confirmation.json` | confirm the booking fields |
| `trip_plan_ready.json` | the approved plan |
| `trip_hike_active.json` | hike running, check-in timer on |

They do not include `allowed_actions` yet. Use the table above until the API is built.
A test (`tests/vidhatri/test_api_examples.py`) checks that their nested objects still match the shared formats,
so a schema change cannot silently break the fake responses.

## Open questions

1. **Alert history in the web app.** Francesca (Nov 14): the Notifier has no inbox of its own. It
   sends by its channels and records every attempt in the sent-alert log. The `Alert` format already
   says the app reads alerts, so no contract change is needed. She adds a read-only "list alerts for
   this user" query on that log in her Phase 5 (due Fri Nov 20). She suggests yes, because an alert
   that fails on SMS and email is otherwise invisible. **Rodrigo decides** whether the app shows it.
   If yes, the endpoint is the one in "Proposed, waiting on Phase 5" below.
2. **Sync or async.** The calls above return when the planning run has finished (a few seconds on
   the real LLM). If Rodrigo prefers `202 Accepted` and polling, only the status code changes.
3. **Real-time updates.** Polling `GET /trips/{id}` is enough for the demo. Server-sent events can
   come later.
4. **Auth.** Rodrigo's call. The orchestrator only needs `user_id` on trip creation.
5. **Profile and Watch** still use the orchestrator's own `Profile` until Intake (#29) maps onto the
   shared `UserProfile`. The TripView `profile` shape will change then. Everything else is shared formats.
