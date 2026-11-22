# Web API: endpoint list (v1)

Owner: Vidhatri (orchestration). Consumer: Rodrigo (web app, DevOps). Status: **built** in `app/api.py`
(Rodrigo said yes on Nov 14, with the additions below). Changes from here go through a PR like a schema.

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

- **Auth:** email and password, with a session cookie. The API takes `user_id` from the session only,
  never from the request body or the URL (a body with an extra field such as `user_id` is a 422), and
  answers 404 (not 403) for another user's trip, so nobody can tell whether a trip exists. Passwords
  are hashed with scrypt. The cookie `trailmate_session` is `HttpOnly`, `Secure` and `SameSite=Lax`,
  holds a random token, and the server stores only its hash. Every POST, PUT and DELETE must send the
  session's CSRF token in the `X-CSRF-Token` header (sign-up, log-in and `GET /auth/session` return it).
  Five wrong passwords lock the account for five minutes (429), and a wrong email and a wrong password
  give the same answer. Every response is `Cache-Control: no-store`.
- The web app must not put the CSRF token or any user data in a URL.

| HTTP | `code` | When |
|---|---|---|
| 401 | `not_signed_in`, `bad_login`, `bad_key` | no session, wrong email or password, wrong service key |
| 403 | `bad_csrf`, `bad_password` | the CSRF token is missing or wrong; the password for `DELETE /me` is wrong |
| 409 | `email_taken` | sign-up with an email that already has an account |
| 429 | `too_many_attempts` | too many wrong passwords |
| 500 | `internal_error` | a crash; the message is always the same and shows nothing from inside |
| 503 | `internal_off` | the `/internal` endpoints are switched off (no `INTERNAL_API_KEY`) |

## Endpoints for the web app

| Method and path | Does | Body | Allowed when status is |
|---|---|---|---|
| `GET /health` | liveness (outside `/api/v1`) | none | any |
| `GET /status` | which agents are real and which are stubs (`stub_agents`), the real alert channels (`alert_channels`: `sms`, `email`), whether alerts reach people (`alerts_reach_people`, true only with a real text or email channel), and where campsite openings come from (`availability`: `replay` of saved answers or `stub`). No user data. | none | any |
| `POST /auth/signup` | create an account and sign in (201) | `{"email", "password", "display_name"}` | none |
| `POST /auth/login` | sign in | `{"email", "password"}` | none |
| `POST /auth/logout` | end the session (204) | none | signed in |
| `GET /auth/session` | who am I, plus the CSRF token | none | signed in |
| `GET /trips` | the user's trips, newest first (the trip list screen) | none | any |
| `POST /trips` | start a trip | none | none yet |
| `GET /trips/{id}` | the TripView | none | any |
| `GET /trips/{id}/events` | the event trail (why the app did what it did): `event_id`, `type`, `producer`, `created_at`, never the payloads | none | any |
| `POST /trips/{id}/messages` | one chat message to Intake. The response is the TripView plus `intake`: `{reply, question, complete, has_booking, warnings}` | `{"message": str}` | `intake` |
| `POST /trips/{id}/booking-email` | paste the booking email | `{"email_text": str}` | `intake`, `watching`, `awaiting_booking` |
| `POST /trips/{id}/confirm` | the human-approval step | `{"confirmed_fields": [str], "corrections": {field: value}, "cancel": bool}` | `awaiting_confirmation` |
| `POST /trips/{id}/replan` | plan again with fresh data | `{"reason": str}` (optional) | `plan_ready`, `escalated` |
| `POST /trips/{id}/escalation/resolve` | the user's choice after a stop | `{"choice": status, "reason": str}` | `escalated` |
| `POST /trips/{id}/hikes/{hike_ref}/start` | "Start hike": the check-in timer starts | none | `plan_ready` |
| `POST /trips/{id}/hikes/{hike_ref}/check-in` | "I'm back" | none | `hike_active`, `overdue` |
| `POST /trips/{id}/hikes/{hike_ref}/extend` | move the return time later | `{"new_return": datetime}` | `hike_active`, `overdue` |
| `POST /trips/{id}/finish` | end the trip, delete location data | none | `plan_ready` |
| `POST /trips/{id}/cancel` | cancel | none | any status except `hike_active` and `overdue` (cancelling twice is fine) |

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
- `cancel` during a hike is a 409 ("tap I'm back first"). Cancelling would stop the check-in timer
  and so the late-hiker alert. The hiker checks in, then cancels.

### Agreed, waiting on Phase 5

| Method and path | Does | Body | Allowed when status is |
|---|---|---|---|
| `GET /trips/{id}/alerts` | the user's alert history, newest first: `alert_id`, `kind`, `channel`, `created_at`, and whether it was sent or failed | none | any |

Rodrigo will build the screen once it exists. Read-only, backed by the Notifier's sent-alert log (Francesca's query, due Nov 20). Not built, and
not in the fake responses yet. Each entry is an `Alert` (`schemas/alert.py`) plus the log's own
sent or failed status for that attempt (the `Alert` format has no such field, so Francesca says
where it lives). Never phone numbers or email addresses.

## Account endpoints (added at Rodrigo's request)

| Method and path | Does | Body | Rules |
|---|---|---|---|
| `GET /me/profile` | account, profile, and contacts | none | Each contact is `contact_id`, `role`, `name`, `relationship`, a masked `phone` (`***-**42`), a masked `email` (`s***@example.com`) and `informed`. The full number never leaves the server. |
| `PUT /me/profile` | change the profile, including contacts | `{display_name, experience, fitness_level, recent_longest_miles, recent_climb_ft, contacts:[{contact_id?, role, name, relationship, phone, email, informed}]}` | A contact sent with its `contact_id` and no phone or email keeps the stored ones (the page only ever saw the masked version). A `contact_id` that is not the user's is a 422. At most 2 emergency contacts. This is the only place contacts change. An email or a chat message can never change them. Removing the last contact while a hike is `hike_active` or `overdue` is a 409. |
| `DELETE /me` | delete the account and all its data (204) | `{"password": str}` | See below. |

`DELETE /me` removes the user's trips, saved trip progress, watches, contacts, location data and
alert history. It is a 409 while any of the user's trips is `hike_active` or `overdue`, because
deleting would silently stop a late-hiker alert. The user checks in first. It asks for the password
again, and the web app asks "are you sure" first. It cannot be undone.

The profile now belongs to the user, not to one trip, so Intake and the Planner read it from this
store instead of keeping their own copy. That is a change on my side (see "What changes in the
orchestrator").

## Endpoints for the backend only (not for the web app)

A scheduler or the monitor calls these. They need the service key in the `X-Internal-Key` header (`INTERNAL_API_KEY` in `.env.example`; without it these endpoints answer 503). Compare it in constant time and never log it. A user session cookie never works here.

| Method and path | Does | Called by |
|---|---|---|
| `POST /internal/tick/availability` | one poll of the Availability Monitor; new openings reach the Notifier | scheduler, every few minutes |
| `POST /internal/tick/checkins` | one tick of the Check-in timer; overdue hikes alert contacts | scheduler, every minute |
| `POST /internal/events` | an `Event` envelope from a monitor running outside the graph | monitor |

When the app runs with `SCHEDULER=on` (the default), it calls the first two itself, every minute for
check-ins and every five minutes for availability, in two separate loops, so a slow availability poll
can never delay a late-hiker tick. A tick that fails is logged and the loop goes on.

A third loop runs **once a day** (housekeeping, no web endpoint): it ends the trips whose watch has run
out (the last day wanted passed, with a day of margin; the trip becomes `cancelled`) and asks Intake
to delete chats nobody finished in 30 days. Both exist so that personal data does not stay when no
trip end ever comes (CLAUDE.md: delete it after the trip).

Quiet hours never apply to late-hiker alerts, so `tick/checkins` must not be paused or delayed by them.

**Deploying (Render, Railway):**
- **Run one worker only.** The scheduler and the log-in lockout counter live inside the app process.
  With two workers, check-in ticks would run twice and the lockout count would be split.
- **The five-minute availability tick is a ceiling, not a promise.** The real Monitor keeps its own
  minimum interval and back-off. For the demo it uses replay. Live Recreation.gov polling stays off
  (ADR 006) until the team has read the Terms of Use and agreed.
- **Slow ticks do not freeze the app.** Neither tick holds the Orchestrator's lock while it waits on
  the Monitor or on the alert writer; the lock is taken again only to apply the result.
- Locally over plain http, set `COOKIE_SECURE=false` in `.env` if the log-in cookie does not stick
  (Safari).

## TripView

```
trip_id                 string
status                  one of the 16 statuses (list below)
updated_at              datetime
allowed_actions         [string]   what the web app may offer now (table below)
profile                 UserProfile | null        (schemas/user_profile.py; no numbers, no contacts)
emergency_contacts      [{contact_id, name}]       an ID and a name, never a number
contact_warnings        [string]                   one line for each emergency contact with no email address (a late-hiker alert cannot reach them). Only when email is the only real alert channel; otherwise `[]`. Show each beside the contacts. When no contact has an email, `start_hike` is not offered and a start is a 409 ("add an email for at least one contact in your profile").
watch                   Watch | null              (schemas/watch.py)
opening                 Opening | null            (schemas/opening.py, includes the booking link)
pending_confirmation    {fields, source_text, unconfirmed, missing} | null
reservation             Reservation | null        (schemas/reservation.py)
plan                    HikePlan | null           (schemas/hike_plan.py)
safety                  SafetyResult | null       (schemas/safety_result.py)
plan_notes              string | null             warnings for a plan that passed, in plain words (icy footing, storms after the hike). Show them beside the plan.
review                  ReviewResult | null       (schemas/review_result.py)
escalation              {reason, message, details, resume_to:[status], created_at} | null
check_ins               {hike_ref: CheckIn}       (schemas/check_in.py)
```

`escalation.message` is already plain words for the user. Show it as it is, and offer one button
per entry in `escalation.resume_to`.
When a campsite alert could not be sent (`reason: notify_failed`), the message also says which site opened and why it was not sent. `details` has `campground`, `site`, `arrival`, `departure` and `why` (`held_quiet_hours` or `send_failed`). The raw error text is never shown.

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
| `plan_ready` | the plan, `plan_notes`, the booking details | `start_hike`, `replan`, `finish`, `cancel` |
| `hike_active` | countdown to the planned return, "I'm back" | `check_in`, `extend_return` |
| `overdue` | "you are overdue; your contacts will be told" (the app does not wait for the user) | `check_in`, `extend_return` |

**When a hike can start.** The late-hiker timer runs on when the hiker really starts, so `POST .../hikes/{hike_ref}/start` follows these rules (a refusal is a `409` in plain words):
- Only on the hike's own day, in park time. Tomorrow's hike cannot start today; a hike whose day has passed has to be planned again.
- A late start moves "back by" by the same delay, so the hiker is not reported late while still walking at the planned pace. The new time is in `check_ins[...].expected_return_at`: show it as "Be back by". An early start keeps the planned return.
- A late start that would end after sunset is refused ("plan again for an earlier or shorter hike").
- The contacts' alert says when the hiker really left.
- `allowed_actions` contains `start_hike` only when at least one hike can start right now.

`extend_return` is offered only until the emergency contacts have been sent an alert (the check-in's `status` is `pending` or `overdue`). Once it is `escalated`, only `check_in` is left: show "Your emergency contacts have already been sent an alert. Tap I'm back so they get an all-clear." A call to `extend` after that gets a plain `409`.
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

They include `allowed_actions`. They are produced by `orchestrator/api_view.py`, the one place that
decides what the web app sees. Rebuild them with `python -m orchestrator.api_view --write-examples`.
A test fails when they are out of date, or when a nested object stops matching the shared formats,
so a change cannot silently break the fake responses.

## Decisions (Rodrigo, Nov 14)

1. **Alert history:** yes, show it. Francesca adds the read-only query in her Phase 5 (Nov 20).
2. **Sync:** calls return when planning finishes. The web app shows a spinner.
3. **Updates:** polling `GET /trips/{id}` is enough for the demo.
4. **Auth:** email and password, session cookie, `user_id` from the session only (see Conventions).

## What was built on the orchestrator side

Built in #41 and this PR: trips have an owner, trips are saved (memory and Postgres) and survive a
restart, `delete_user`, and a per-user profile with contacts in a user store. The TripView `profile`
is the shared `UserProfile`.

## Open questions

1. **Where the sent or failed status lives.** The `Alert` format has no such field, so Francesca says
   where the log keeps it.
2. **Real-time updates.** Polling is enough for now. Server-sent events can come later.
