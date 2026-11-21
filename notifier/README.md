# Notifier (Francesca)

Sends campsite alerts and late-hiker safety messages by SMS (Twilio) and email (SMTP).

```
python -m notifier --demo --channel console          # shows the alert on screen, sends nothing
python -m notifier --check-numbers +12075550101 ...   # which numbers can the Twilio trial text? (read-only call)
python -m notifier --demo --channel sms --really-send --to +1...   # ONE real text: ask first
```

## Two entry points
| Caller | Method | What it sends |
|---|---|---|
| Orchestrator (`NotifierAgent` port) | `notify_opening(opening, watch, now) -> Alert` | a campsite opened |
| Check-in Monitor (`Notifier` protocol) | `send(message)` | late hiker, check-in reminder, all clear, off-route warning |

Also: `history(recipient_ref)` (for `GET /trips/{id}/alerts`: alert_id, kind, channel, created_at,
sent/failed, newest first) and `forget(recipient_ref)` (delete after the trip).

## Rules, and where they are tested (`tests/francesca/notifier/`)
- **Never twice.** Opening key = `opening_id|first_seen_at` (the same as the Orchestrator's event
  id). A site that is taken and freed again has a new `first_seen_at` and alerts again. Each channel
  is tracked separately, so a retry only repeats the channel that failed.
- **Quiet hours: campsite alerts only.** In quiet hours a campsite alert goes by email right away.
  With no email it is **held**: `NotifyFailed("alert held: quiet hours ...")`, so the user sees "we
  found an opening but could not send you the alert" in the app. Safety messages ignore quiet hours
  and use every channel the person has.
- **SMS first, email as the backup.** A failed channel is logged and the next one tried. If nobody was
  reached, `NotifyFailed` is raised: the caller must never think an alert went out when it did not.
- **The link is built by code** (`links.py`): `https://www.recreation.gov/camping/campsites/<id>` (the
  campground page if the ID is odd). Recreation.gov documents no date parameters, so the dates are in the
  text. The words come from a template; `LLMWriter` may rephrase, but only if `post_check` passes (every
  number, month and weekday from the facts, no link, no "we booked"), else the template is sent.
  The LLM sees the Opening and the watch nickname only.
- **No private data in the log.** `sent_log.py` stores no phone numbers, addresses or message text
  (only the campsite Alert JSON, so a repeat returns the same Alert).

## Wiring (not done here: other people's folders)
- `app/wiring.py`: replace `ConsoleNotifier()` with `Notifier(directory, channels, SqliteSentLog(path))`
  and the stub `notifier` agent with the same object. `directory` must find **every** `recipient_ref` the
  Check-in Monitor uses: the emergency contacts **and the hiker** (their own reminder uses `hiker_ref`).
- Channels: `TwilioSmsChannel.from_env(os.environ)` and `SmtpEmailChannel.from_env(os.environ)`
  (variables in `.env.example`). With no SMTP settings, pass only `{"sms": ...}`.
- `alerts_reach_people` is true when at least one real channel (text or email) is set up.

## Twilio trial: SMS needs a paid account
A free Twilio trial can only send Twilio's predefined templates (error 572006), and our alerts are custom
text. So SMS cannot be used on the free trial; the demo uses email (set the five `SMTP_*` variables and
leave the three `TWILIO_*` ones empty). With a paid account, set the `TWILIO_*` variables and SMS works
with no code change. Until an account is upgraded, it can only text numbers verified in the Twilio console; a text to
another number fails with error 21608 (`NotVerified`) and the Notifier falls back to email. `--check-numbers` lists which numbers Twilio knows as verified; an empty or wrong setting prints
one plain line.

## The sent log: SQLite file or Postgres
`SqliteSentLog(path)` needs a disk that survives a redeploy. The free Render plan has none, so use
`PostgresSentLog(conn)` there (same methods; `conn` is the app's Postgres connection in autocommit
mode; it creates the `notifier_attempts` table itself). Run its tests against a real database with
`DATABASE_URL=... python -m pytest tests/francesca/notifier/test_sent_log.py -m live`.
