# Intake agent

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Tue Nov 17

Intake asks the user **one question at a time**, in plain words, and builds their profile,
fitness answers, up to 2 emergency contacts and (if they have no booking yet) a campsite
**Watch**. The questions and every rule behind them are in [QUESTIONS.md](QUESTIONS.md) (#5).

## How to use it

```python
from agents.intake import IntakeAgent

intake = IntakeAgent()
r = intake.handle("t-1", "hello")        # starts: "Hi! ... What should we call you?"
r = intake.handle("t-1", "Maya")         # an answer: a choice's label, value or number, or text
r = intake.handle("t-1", "change park")  # the review screen's Change buttons
r = intake.answer("t-1", "sleeping", {"sleep": "tent", "accessible": True})  # from the app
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
- **Own copies of the shared formats.** `models.py` uses the exact field names of
  `UserProfile`, `Contact` and `Watch` from #4 (schema 2.0.0), plus the fields Francesca
  announced on #5 (`Watch.trip_id`, `filters.equipment`, `filters.vehicle_length_ft`). This
  package doesn't import unmerged code. The Orchestrator's adapter builds the shared
  objects from these, like the Reviewer and Check-in adapters.
- **Answers to numbers** for `UserProfile`: bounded ranges use the top of the range
  (QUESTIONS.md Q14). Open-ended answers use the lower bound, the cautious side:
  "More than 12 miles" → 12, "a big climb (more than 2,000 ft)" → 2,000. "Mostly flat" →
  300 ft and "some small hills" → 800 ft. These only decide whether Safety's fitness band
  steps up one place.
- **Data refresh:** the campground tables are read once and cached. After Hussain's weekly
  data refresh, restart the server or call `agents.intake.data.refresh()`, or new season
  dates won't be seen. Peak-season dates only cover one year (2027 now), so a date in
  another year is treated as possibly peak: the stricter stay limit applies.
- **Saving:** sessions are plain JSON in a `SessionStore`. `InMemoryStore` is used for now;
  the memory task (Tue Nov 17) adds one that survives a restart.

## Open questions

- **User ID (#23):** the port is `handle(trip_id, message)`, but a profile belongs to a user and
  is reused across trips. Until the port has a user ID, Intake makes one from the trip
  (`u-<trip_id>`). `handle()` already accepts `user_id=` for when it does.
- **Q15 numbers:** the climb values above should be added to QUESTIONS.md (Q15) so the doc
  and the code match.

## Tests

`tests/sahana/test_intake_agent.py`:

```bash
python -m pytest tests/sahana/test_intake_agent.py -q
```
