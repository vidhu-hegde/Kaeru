# Intake agent

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Tue Nov 17

Intake asks the user **one question at a time**, in plain words, and builds their profile,
fitness answers, up to 2 emergency contacts and (if they have no booking yet) a campsite
**Watch**. The questions and every rule behind them are in [QUESTIONS.md](QUESTIONS.md) (#5).

## How to use it

```python
from agents.intake import IntakeAgent

intake = IntakeAgent()
# Starts: "Hi! ... What should we call you?"
r = intake.handle("t-1", "hello")
# An answer: a choice's label, value or number, or text.
r = intake.handle("t-1", "Maya")
# The review screen's Change buttons.
r = intake.handle("t-1", "change park")
# A structured answer from the app.
r = intake.answer("t-1", "sleeping", {"sleep": "tent", "accessible": True})
```

Every call returns an `IntakeResult`:

| Field | What it is |
|---|---|
| `reply` | What to say to the user next (any error or warning, then the next question) |
| `question` | The question on screen: `id`, `text`, `kind`, `choices`, `checkbox`, `note` (`None` once complete) |
| `complete` | The user tapped "Looks good, save it" after their last change |
| `has_booking` | They already booked: the Confirmation Reader takes over next |
| `profile` | `UserProfile` (Planner and Safety read it) |
| `contacts` | `Contact`s: `role="self"` for campsite alerts, `role="emergency"` (1 or 2) |
| `watch` | `Watch`, only if they have no booking yet |
| `warnings` | e.g. "The park hasn't announced its dates for then yet." |

`handle(trip_id, message)` matches the Orchestrator's `IntakeAgent` port (#23).

## Changing one answer never loses the others

When the user changes an answer, every other answer is checked again:

- only answers that **no longer pass** are cleared and asked again, and the reply says which
  (e.g. a new park re-asks the campground; shorter dates re-ask "fewest nights" only if the
  old answer no longer fits)
- answers to questions that **stop applying are kept**, just not used. Switching from an RV to
  a tent hides the length question, and switching back brings the old answer back without
  asking
- after any change the user must confirm the review screen again

## Checks (all code, never an LLM)

Dates in the future · campground closed / open / not announced yet (`campgrounds.csv`) ·
1 to 4 nights · park-wide stay limits, this trip only · fewest nights fits the trip ·
group size up to the sites' `max_people` · US mobile numbers (stored as `+12075551234`) ·
email · a contact's number isn't the user's own or the first contact's · one emergency
contact required, two at most · the trip name has no names, phone numbers or emails
(it's the only Watch detail the Notifier's LLM sees).

## Decisions in this version

- **No LLM yet.** The questions are fixed plain-language text from QUESTIONS.md, and every
  check is code anyway. Wording could later go through the shared LLM runner without
  changing the flow.
- **Shared formats.** The profile, contacts and Watch are the shared `UserProfile`,
  `Contact` and `Watch` from `schemas/` (#4, schema 2.0.0), so every agent gets them exactly
  as defined there. Only `Question`, `Choice` and `IntakeResult` are Intake's own.
- **Answers to numbers** for `UserProfile`: each range uses its **middle** ("2–5 miles" →
  3.5, "a long climb" → 1,500 ft), and open-ended answers their lower bound ("More than 12
  miles" → 12, "a big climb" → 2,000 ft). The top of the range overrated fitness (Supriya,
  #29). The full list is in QUESTIONS.md Q14–Q15. These only decide whether Safety's fitness
  band steps up one place; the review screen's band text matches Safety's `hike_step` for all
  480 answer combinations.
- **Data refresh:** the campground tables are read once and cached. After Hussain's weekly
  data refresh, restart the server or call `agents.intake.data.refresh()`, or new season
  dates won't be seen. Peak-season dates only cover one year (2027 now), so a date in
  another year is treated as possibly peak: the stricter stay limit applies.
- **Saving:** each trip's conversation is plain JSON in a `SessionStore`, so a restart picks
  up at the next unanswered question. `InMemoryStore` for tests and local runs;
  `PostgresSessionStore` (`agents/intake/postgres.py`) for the app, in the `orch_intake_sessions`
  table, created on first use. Finished profiles and contacts move to the Orchestrator's user
  store (#41); this table only holds the conversation.
- **Forgetting:** `intake.forget(trip_id)` deletes every answer saved for that trip, including
  names, phone numbers and emails. The Orchestrator calls it when an account is deleted or a
  trip is over (CLAUDE.md: delete personal data after the trip). Safe to call twice.
- **Abandoned conversations:** someone who stops halfway through the questions never reaches a
  trip end or an account deletion, so `forget` never runs for them. `intake.forget_unfinished()`
  deletes every conversation the user never confirmed and hasn't touched for **30 days**
  (`STALE_AFTER`), names and phone numbers included. Answering any question restarts the 30
  days, and finished conversations are never touched. Run it once a day from the scheduler
  (Supriya, #46).

```python
from agents.intake import IntakeAgent
from agents.intake.postgres import PostgresSessionStore, connect

intake = IntakeAgent(store=PostgresSessionStore(connect(DATABASE_URL)))
intake.forget("t-1")  # e.g. from delete_user
intake.forget_unfinished()  # once a day: abandoned conversations older than 30 days
```

## Open questions

- **User ID (#23):** the port is `handle(trip_id, message)`, but a profile belongs to a user and
  is reused across trips. Until the port has a user ID, Intake makes one from the trip
  (`u-<trip_id>`). `handle()` already accepts `user_id=` for when it does.

## Tests

`tests/sahana/test_intake_agent.py` and `test_intake_memory.py` (restart and forget, on both
stores). The real-database test is marked `live`: start the Docker database and set
`DATABASE_URL` (see `.env.example`) to run it.

```bash
python -m pytest tests/sahana/test_intake_agent.py -q
```
