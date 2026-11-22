# 008. How the Notifier sends, and what it does in quiet hours

**Status:** accepted 2026-11-22 (proposed 2026-11-18, Francesca). Vidhatri (wiring: #73, #104) and Supriya (safety messages: #84) agreed in review; Rodrigo's yes on SMTP and the deploy is not recorded in the repo. **Date:** 2026-11-18.

## Context
Two callers: the Orchestrator (a campsite opened) and the Check-in Monitor (late hiker and related
messages). CLAUDE.md: never alert twice for the same opening; quiet hours apply to campsite alerts
only, never to late-hiker alerts; links are built by code; LLMs write words, not facts.

## Decisions
1. **Dedupe key = `opening_id|first_seen_at`** (the Orchestrator's event id). A reopened site is a
   new opening. Tracked per channel in a SQLite log, so a restart or a retry never double-sends.
2. **Quiet hours: campsite alerts go by email at once; with no email they are held** and reported as
   `NotifyFailed`. We do not text at night, and we do not silently drop it: an opening can be gone in
   minutes, so the user is told in the app. (Alternative: send the SMS anyway. Rejected: it breaks the
   user's own setting.) Safety messages use every channel, any time.
3. **SMS first, email as the backup,** each attempt logged. All channels failing raises, so the Check-in
   Monitor and the Orchestrator never think a message went out when it did not.
4. **Link to the exact campsite, dates in the text.** Recreation.gov documents no date parameters for its
   campsite pages (checked 2026-11-18), so we do not invent any. The campground page is the fallback.
5. **Words: template by default, LLM optional behind a post-check.** The model sees only the Opening
   and the watch nickname (wrapped as untrusted text); its answer is used only if every number, month
   and weekday is in the facts, there is no link, no "we booked", and it names the site and campground.
6. **No private data in the log:** no phone numbers, addresses or message text. `forget()` deletes a
   person's rows after the trip.

## Consequences
- The Check-in Monitor sends the hiker's own reminder to `hiker_ref`, so the directory must know the hiker too.
- Found while testing: the Monitor stops at the first failed send (`xfail` test `test_ports.py`). If the
  hiker's reminder fails, emergency contacts are not alerted. Issue for Supriya.
- Twilio trial: only verified numbers can be texted; email covers the rest (`--check-numbers`).

## Update 2026-11-19: the Twilio free trial cannot send our alerts
Found by trying one real text: Twilio answered error 572006 ("Invalid template name"). Its documentation
says trial accounts can only use predefined SMS templates (https://www.twilio.com/docs/api/errors/572006.md).
Our alerts are custom text (site, dates, link), so SMS needs a paid account. We chose not to pay.
- **Email is the live channel for the demo.** One real email through a free Gmail SMTP login (app password)
  reached an inbox on 2026-11-19. Leave the three `TWILIO_*` settings empty so the Notifier skips SMS and
  does not try, fail and fall back on every alert.
- **The SMS adapter stays**, with its fake-channel tests, so a paid account works with no code change.
  The report says live SMS was not sent and why.
- Because email is now the main channel, every user and emergency contact needs an email address. A
  campsite alert held for quiet hours (decision 2) only goes out when the contact has one.
- Not decided: a free push channel such as Telegram (recipients must start the bot; the shared
  `Contact` format has no chat id). Only if there is time, as a demo extra.
