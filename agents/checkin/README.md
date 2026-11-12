# Check-in Monitor

**Owner:** Supriya Patil · **Workstream:** Safety and ethics · **Due:** Fri Nov 20

When a hiker taps **Start hike**, a timer starts on the server. If they don't tap
**I'm back** in time, their emergency contacts get a text with the hike plan. It runs on the
server, so it works even when the hiker has no phone signal.

## What happens, step by step

**Grace period** (how long we wait after the planned return before alerting contacts):
**60 minutes** for a hike of 3 hours or less, **120 minutes** for a longer hike. People stop
for breaks and photos, and longer hikes drift more.

Example: a 3-hour hike, planned return **3:00 pm**, so the grace period is **60 minutes**.

| Time | What happens | Status |
|---|---|---|
| Start | Hiker taps Start hike | `pending` |
| 3:00 pm | Hiker gets a reminder: "Tap I'm back. If we don't hear from you by 4:00 pm, we'll text your emergency contacts." | `overdue` |
| 4:00 pm | Each emergency contact gets **one** alert with the hike plan | `escalated` |
| Any time | Hiker taps I'm back. If contacts were already alerted, they get an "all clear" | `checked_in` |

- **Extend:** before contacts are alerted, the hiker can move the return time later (for
  example if the plan changed for weather). The new time is used for the reminder and alert.
- **Never twice:** each message has an idempotency key, so nobody gets the same alert twice,
  even if the timer runs again or the server restarts.
- **Missed timer runs:** if the server was down, the alert goes out on the first run after it
  comes back (late, but not lost).

## Rules it follows (CLAUDE.md)

- Late-hiker alerts **ignore quiet hours**. They go out at any hour.
- The app **never contacts rescue services**. The alert gives the contact the plan and says
  "If you can't reach them and are worried, call 911", leaving the choice to them.
- **No live location** is stored: only the plan (trail, trailhead, times). `forget_trip`
  deletes the check-ins after the trip.
- **At least one emergency contact** is needed to start a hike (Intake question O1), at most two.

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
  (people stop for photos and breaks) against getting help sooner. Note: the daylight rule
  plans hikes back 60 minutes before sunset, so on a long hike the alert can come after dark.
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
- **AI-written alert:** the plan says the AI writes the alert. Until the shared LLM runner
  (`llm/`) exists, `messages.py` uses fixed templates with real times and names. They stay as
  the backup.
- **Off-route check** with recorded GPS hikes (due Tue Nov 24).
