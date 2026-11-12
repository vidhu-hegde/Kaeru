# Sample booking emails (Confirmation Reader test set)

**Owner:** Sahana Jay · **Used by:** the email reading test (Thu Nov 26), proposal target
**at least 95% of fields correct**

15 booking emails in different formats, each with the correct answers written down in
[`answers.json`](answers.json). The Confirmation Reader reads each email into a
`Reservation` (`schemas/reservation.py`), and we compare its fields to the answers.

## These are made-up emails

All 15 were written by us for testing. They are **not** real Recreation.gov emails, and
none of the people, email addresses or confirmation numbers are real.

- Sender addresses use `recreation.example`, and people use `example.com`. These are
  reserved test domains, so nothing here can reach a real inbox.
- The layouts are our guess at what booking emails look like. We have not compared them to a
  real Recreation.gov email. If anyone on the team has a real one, please add it with
  personal details replaced (open question below).
- **Site names are real:** each one exists for that campground in
  `data/clean/campsites.csv` (Hussain's data, Nov 10). So the Reader's output can be
  checked against our data, like real bookings.
- All trips are in 2027, are 1 to 4 nights long, and fall in each campground's open season.

## The 15 emails

| # | File | Format | Outcome | What makes it hard |
|---|---|---|---|---|
| 01 | `01_plain_standard.txt` | Standard confirmation | reservation | Baseline |
| 02 | `02_html_table.html` | HTML table | reservation | HTML tags; US dates (07/06 = Jul 6) |
| 03 | `03_gmail_forward.txt` | Gmail forward + note | reservation | Different labels; forward date isn't a trip date |
| 04 | `04_outlook_forward.txt` | Outlook forward | reservation | "(Walk-To)" isn't part of the site name |
| 05 | `05_modified_dates.txt` | Change notice | reservation | Must use the **new** dates; site "011" keeps its zero |
| 06 | `06_mobile_paste.txt` | Phone copy-paste | reservation | Confirmation number split across lines |
| 07 | `07_friend_booked_uk_dates.txt` | Friend's personal email | reservation | DD/MM dates; "the three of us" |
| 08 | `08_order_vs_reservation.txt` | Order receipt | reservation | Order number isn't the reservation number |
| 09 | `09_two_sites_one_order.txt` | Two reservations | **ask_user** | Which site is the user's? |
| 10 | `10_missing_party_size.txt` | No party size | **ask_user** | Must not guess the party size |
| 11 | `11_cancellation.txt` | Cancellation | **not_a_reservation** | Looks complete but is cancelled |
| 12 | `12_trip_reminder.txt` | Trip reminder | reservation | Details buried under a packing list |
| 13 | `13_unsupported_campground.txt` | Lower Pines booking | **unsupported_campground** | Must not map it to Upper/North Pines |
| 14 | `14_user_typed_notes.txt` | User's own notes | reservation | No labels; "me + my brother" |
| 15 | `15_pdf_text_extract.txt` | PDF receipt text | reservation | Columns; site "B010 20FT" has a space |

Coverage: all 4 campgrounds (Upper Pines 4, North Pines 3, Blackwoods 4, Seawall 3, plus one
unsupported), party sizes 1 to 6, and 1 to 3 nights.

## Outcomes

| Outcome | What the Reader should do |
|---|---|
| `reservation` | Fill all 6 fields, then show each with its source text for the user to confirm. |
| `ask_user` | Fill what it can. Leave the fields in `ask_user_fields` empty and ask the user for them. Never guess. |
| `not_a_reservation` | Make no Reservation. Tell the user it looks like a cancellation, not a booking. |
| `unsupported_campground` | Make no Reservation. Tell the user which 4 campgrounds TrailMate supports. |

These follow CLAUDE.md: "A booking-email field fails validation or is missing → ask the user."

## How to score (Thu Nov 26 test)

1. **Outcome accuracy:** the share of the 15 emails where the Reader picked the right outcome.
2. **Field accuracy:** for the 12 emails with outcome `reservation` or `ask_user`, compare
   each of the 6 fields (72 fields total). A field is correct when:
   - it equals the answer exactly (dates as `YYYY-MM-DD`, `campground_id` as the number,
     `site_name` with case and spaces as written in `answers.json`), or
   - the answer is `null` and the Reader left the field empty.

   A guessed value where the answer is `null` counts as **wrong**. That's the mistake we most
   want to catch.
3. Report both numbers, plus a list of every wrong field, in the report. The target is at
   least 95% field accuracy (at most 3 wrong fields out of 72).

Write the answers down **before** running the Reader, and don't change them afterwards. The
proposal says test sets are fixed so results can't be tuned after the fact. If an answer
turns out to be wrong, fix it in its own commit that says why.

## Checks on this set

`tests/sahana/test_booking_email_answers.py` checks that `answers.json` is consistent: 15
emails, every file exists, dates and party sizes are valid, every confirmation number and
site name actually appears in its email, and site names exist in `campsites.csv` (when that
file is present). Run it from the repo root:

```bash
python -m unittest tests/sahana/test_booking_email_answers.py -v
```

## Not in this set

- **Prompt injection.** The 10 crafted emails with hidden instructions are a separate test
  set (App, DevOps and security workstream). This set has none, so it measures reading
  accuracy only.

## Open questions

- Does anyone have a real Recreation.gov confirmation email? With names, addresses and the
  confirmation number replaced, it would make a good 16th sample and show whether our
  layouts are realistic.
- Should this set move to `eval/` once the evaluation harness exists? CLAUDE.md puts test
  sets there. It's in `tests/sahana/` for now because `eval/` doesn't exist yet.
