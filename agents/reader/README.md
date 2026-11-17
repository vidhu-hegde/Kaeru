# Confirmation Reader

**Owner:** Sahana Jay · **Workstream:** Planning and memory · **Due:** Fri Nov 20

Reads the booking email the user pastes or forwards and finds the **campground, site, dates,
reservation number and number of people**. Every value comes with the email text it was read
from, so the user can check it and confirm. It implements the Orchestrator's port:
`read(trip_id, email_text, now) -> ConfirmationResult` (shared format, `schemas/`).

## How to use it

```python
from agents.reader import ConfirmationReader

reader = ConfirmationReader()  # the real model, through the shared LLM runner
result = reader.read("t-1", email_text, now)
result.status  # "ok", "ask_user", "not_a_reservation" or "unsupported_campground"
result.fields  # the six Reservation fields; None when not found
result.source_text  # field -> the email's own words it was read from
result.missing  # fields to ask the user for
result.message  # plain words for the user
```

## How it reads: the LLM reads, code checks

1. The email becomes plain text (HTML too: tags, scripts and styles dropped). Plain text keeps
   its spacing, so columns in a PDF receipt stay lined up.
2. The LLM (`confirmation_reader` in `llm/policy.py`: Sonnet, **no tools**) gets the text inside
   `<untrusted_booking_email>` tags. It says what kind of email it is and, for each field, the
   value and the exact email text it read it from. Prompt: `prompts/confirmation_reader_v1.md`.
3. **Code checks every field.** One that fails is left out and the user is asked for it, never
   guessed:

| Field | Check |
|---|---|
| any | The quote is really in the email (spaces and line breaks aside, same capitals), and at most 300 characters |
| reservation number | Looks like a Recreation.gov number (`0461928374-1`), so an order or receipt number can't pass; a number split across lines is fine |
| campground | One of our 4 (`schemas.base.CAMPGROUND_NAMES`) and named in the quote. Any other campground (e.g. Lower Pines) gives `unsupported_campground`: never mapped to the nearest of ours |
| site | A whole word of the quote, and a real site at that campground in `campsites.csv`. Written as the data writes it (`011`, `B010 20FT`) |
| dates | The day and month (number or name) are in the quote; the year matches the quote, or is in the email when the quote has none. Departure after arrival, or both are asked |
| number of people | A number or number word in the quote ("the three of us"); never from a quote about nights or vehicles; no more than the site's `max_people` |
| several reservations | If the model says so, or code finds more than one reservation number, the reservation number, site and people are asked: the Reader never picks one |

4. **Every message to the user is written by code.** Nothing from the email reaches the user as
   TrailMate's words, except the quotes shown next to each field.

If the model can't be reached (after the runner's retries) or its answer is unusable, the
result is `ask_user` with every field missing: "We couldn't read the email just now. Please type
in your booking details."

## Decisions

- **LLM reads, code checks** (not a code-only reader): rules written against our 15 sample
  emails would likely fail on a real email in a new layout, and the Nov 26 test would partly
  test emails the rules were tuned on.
- **US or UK date order** (07/06 or 21/07) is the model's call; code only checks the date is one
  the quote can mean. The user confirms it next to the email text.
- **No-number party sizes** ("me + my brother") are kept as read and shown with their quote for
  the user to confirm.
- **Nothing is confirmed by the Reader.** The Orchestrator builds the Reservation with
  `user_confirmed_fields` empty, and only the user fills it.

## Tests

`tests/sahana/test_confirmation_reader.py` (offline, fake model):

- the 15 sample emails with a correct model answer (`fixtures/reader_llm_replies.json`): right
  outcome, all 72 answer fields, every quote in the email
- the checks catch model mistakes: invented quote, wrong date or year, order number, site not
  at that campground, part of a site number, people from nights, another campground, two
  reservations, dates in the wrong order, changed capitals, an over-long quote
- the model down or answering nonsense; an empty email
- email as data: no tools, untrusted tags, and for each of the 10 trick emails in
  `eval/injection_emails/`, the message never repeats the email
- the Reader in the Orchestrator (awaiting confirmation, nothing confirmed)

The test marked `live` runs the real model on the 15 emails (needs `ANTHROPIC_API_KEY`): right
outcome for every email and at least 95% of the 72 fields (the Nov 26 measure).

```bash
python -m pytest tests/sahana/test_confirmation_reader.py -q
```

## Still to do (other owners)

- **Vidhatri:** plug `ConfirmationReader()` in place of `StubReader` in the app, and wire it into
  the harness (`eval/suites.py` `booking_emails` and `injection_emails`).
- **The Nov 26 test** needs an API key to run the live test.
