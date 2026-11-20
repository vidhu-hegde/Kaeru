# Check-in Monitor

**Owner:** Supriya Patil · **Workstream:** Safety and ethics · **Due:** Fri Nov 20

When a hiker taps **Start hike**, a timer starts on the server. If they don't tap
**I'm back** in time, their emergency contacts get an alert (by email, or by text with a paid
SMS account) with the hike plan. It runs on the server, so it works even when the hiker has no
phone signal.

## What happens, step by step

**Grace period** (how long we wait after the planned return before alerting contacts):
**60 minutes** for a hike of 3 hours or less, **120 minutes** for a longer hike. People stop
for breaks and photos, and longer hikes drift more.

**But never later than sunset.** If the grace period would end after dark, contacts are alerted
at sunset instead (searching at night is much harder). Never before the planned return time.
Pass `sunset` (from `Conditions`) to `start_hike`. Example: a 5-hour hike back at 5:00 pm gets
120 minutes, so 7:00 pm; with sunset at 6:15 pm, contacts are alerted at 6:15 pm, and the
reminder says so.

Example: a 3-hour hike, planned return **3:00 pm**, so the grace period is **60 minutes**.

| Time | What happens | Status |
|---|---|---|
| Start | Hiker taps Start hike | `pending` |
| 3:00 pm | Hiker gets a reminder: "Tap I'm back. If we don't hear from you by 4:00 pm, we'll alert your emergency contacts." | `overdue` |
| 4:00 pm | Each emergency contact gets **one** alert with the hike plan | `escalated` |
| Any time | Hiker taps I'm back. If contacts were already alerted, they get an "all clear" | `checked_in` |

- **Extend:** before contacts are alerted, the hiker can move the return time later (for
  example if the plan changed for weather). The new time is used for the reminder and alert.
- **Never twice:** each message has an idempotency key, so nobody gets the same alert twice,
  even if the timer runs again or the server restarts.
- **Missed timer runs:** if the server was down, the alert goes out on the first run after it
  comes back (late, but not lost).
- **A failed send never stops the others (#66):** each message is tried on its own. If the
  hiker's reminder can't be sent, contacts are still alerted; if one contact can't be reached,
  the other still is. If **no** contact was reached, the check-in stays overdue and the next
  run (a minute later) tries again. "I'm back" always works, even if the all-clear can't be
  sent. Failures are logged with no phone numbers or message text.
  Known limit: once one contact is reached, a contact who failed is not tried again.

## Rules it follows (CLAUDE.md)

- Late-hiker alerts **ignore quiet hours**. They go out at any hour.
- The app **never contacts rescue services**. The alert gives the contact the plan and says
  "If you can't reach them and are worried, call 911", leaving the choice to them.
- **No live location** is stored: only the plan (trail, trailhead, times). `forget_trip`
  deletes the check-ins after the trip.
- **At least one emergency contact** is needed to start a hike (Intake question O1), at most two.

## Off-route check (demo)

`offroute.py` replays a recorded GPS hike against the planned trail line (Hussain's
`trails.geojson`). The app doesn't track location in the background; this shows what a future
phone app could do (proposal: "off-route shown with recorded GPS replay").

- A GPS point more than **100 m** from the trail counts as "away". Phone GPS is often 10 to 30 m
  off, so small gaps are normal.
- The hiker is **off route** only after **5 minutes** away in a row, so one bad GPS reading
  never raises an alarm. They're back as soon as a point is near the trail again.
- When off route, the **hiker** gets a warning, once per wrong turn: "You seem to be about 256 m
  off Jordan Pond Path (since 9:44 am). If you're not sure where you are, stop, check your map
  and head back the way you came."
- **Contacts are not alerted for this alone** (GPS can be wrong; people take side paths). If the
  hiker is also late, the late alert adds when they were off the trail: "Our route check saw
  them off the trail from 9:44 am to 10:02 am", or "...has seen them off the trail since
  9:44 am" if they never came back. The time is when they **left** the trail, not when the
  warning went out 5 minutes later (review on #14).
- **No coordinates are kept.** GPS points are checked and thrown away; the check-in stores only
  the two times.
- **The warning needs phone signal.** It goes out by email (or text, with a paid SMS account,
  #84). The overdue timer runs on the server and doesn't need signal, but the off-route warning
  can only reach the hiker where there is coverage.

The two recorded hikes are in `eval/gps_tracks/` (one stays on the trail, one takes a wrong
turn). Both are simulated from the route line; see that folder's README.

```bash
python -m agents.checkin.offroute acad-jordan-pond-path eval/gps_tracks/jordan_pond_off_route.gpx
```

100 m and 5 minutes are team choices.

## Use

```python
from agents.checkin import CheckInMonitor, Contact, HikeDetails, hike_ref_for

monitor = CheckInMonitor(notifier)  # notifier.send(message) is Francesca's Notifier
monitor.start_hike(
    trip_id=...,
    hike_ref=hike_ref_for("2027-07-15", "yose-mist-vernal"),
    hiker_ref=...,
    expected_return_at=...,
    contacts=[Contact(...)],
    details=HikeDetails(...),
    now=now,
    sunset=conditions.sunset,  # alert by sunset at the latest
)
monitor.check_in(hike_ref, now)  # "I'm back" button
monitor.extend(hike_ref, new_time, now)  # change the return time
monitor.tick(now)  # run every minute by the scheduler
CheckIn(**record.contract_fields(now))  # the shared CheckIn format
```

Time is always passed in, so tests move a fake clock instead of waiting.

## Tests

`tests/supriya/test_checkin_monitor.py`, including the proposal's **10 timed check-in tests**
(target: 10 of 10 alerts fire correctly, 0 false alerts). They cover: checking in early, during
the grace period, one minute before the alert and after it; never checking in; extending early
and while late; one contact; no grace period; and an Acadia hike while the server runs in UTC.
Extra tests check the 60/120-minute choice, including a hike of exactly 3 hours.
Result: **10 of 10 correct, 0 false alerts.**

## Choices for the team to confirm

- **Grace period: 60 minutes for hikes of 3 hours or less, 120 minutes for longer hikes.**
  There is no official standard for this; it is a team choice that balances false alarms
  (people stop for photos and breaks) against getting help sooner. Contacts are alerted by
  sunset at the latest (team decision after review on #12).
- **Reminder to the hiker** at the planned return time. It cuts false alarms (the hiker is back
  but forgot to tap), which matters for the "0 false alerts" target.
- **All-clear to contacts** if the hiker checks in after they were alerted, so they don't
  keep worrying.
- The shared `Alert` format only has the kinds `campsite_opening` and `late_hiker`. The
  reminder and the all-clear need two more kinds (`checkin_reminder`, `all_clear`), to agree
  with Francesca.

## Not done yet

- **Connecting the parts:** the real Notifier (Francesca), the scheduler that calls `tick`
  every minute, the Start hike / I'm back buttons (Rodrigo), the "hike started" event
  (Vidhatri), and saving check-ins in Postgres instead of memory.
- **AI-written alert:** `CheckInMonitor(notifier, store, alert_writer=AIAlertWriter(runner))`
  lets the shared LLM runner word the alert (`ai_alert.py`, prompt
  `prompts/late_hiker_alert_v1.md`). The answer is used only if it passes the text guard
  (same times with the same am/pm, no number words that aren't in the facts, all key facts,
  "has not contacted anyone else", no claim that anyone was contacted, no links, at most 480
  characters). The names people type are wrapped as data (`llm.untrusted`). On any failure,
  or after 5 seconds per contact, the fixed template in `messages.py` goes out, so the alert
  is never skipped or held up long by the model. The default is still the template.
