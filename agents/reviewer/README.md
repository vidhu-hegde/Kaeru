# Reviewer

**Owner:** Supriya Patil · **Workstream:** Safety and ethics · **Due:** Fri Nov 20

The last check before the user sees a plan, like a teacher checking homework. It reads the
**whole** plan, and if something is wrong it **sends it back with reasons**. It **never fixes
the plan itself**: fixing is the Planner's job.

## What it checks

| Check | Sends back when | Why it matters |
|---|---|---|
| `booking_not_confirmed` | The user hasn't confirmed every booking detail | Project rule: no planning before the user confirms |
| `safety_missing` / `safety_wrong_plan` / `safety_old_revision` / `safety_flagged` | No safety check, a check for a different trip or an older version of the plan, or the check flagged it | Nothing unsafe reaches the user |
| `data_out_of_date` | The only safety flag is `data_fresh` (no forecast yet, or old data) | The Planner can't fix this, so it goes to the user (see below) |
| `missing_day` | A full day at the park has no hikes | The plan should cover the whole stay |
| `day_outside_stay` / `duplicate_day` | A day is outside the booking dates, or listed twice | Plan doesn't match the booking |
| `empty_plan` | No hikes at all | |
| `unknown_trail` | A trail that isn't one of our 30 | We only plan trails we've checked |
| `wrong_park` | A trail in the other park from the campsite | Yosemite campsite, Acadia trail |
| `numbers_dont_match` | Distance or climb more than 2% off our trail data, including any extra winter walk to the trailhead (Grizzly Giant: +4 mi, +500 ft) | Catches numbers an AI made up |
| `numbers_not_from_tool` | Hike numbers say they didn't come from a math tool (`mcp:...`) | Project rule: numbers come from tools, never an LLM |
| `wrong_date` | A hike listed on one day but starting on another | |
| `times_dont_add_up` | Start to return doesn't match the hike time (more than 5 min off) | A plan that contradicts itself |
| `hikes_overlap` | A hike starts before the previous one ends | Impossible plan |
| `repeated_trail` | The same trail twice in one trip | Boring, and probably a mistake. In December only about 10 Yosemite trails are open, so a long winter trip may run out; that's accepted |
| `same_path_twice` | Two trails on one day that share most of the same path (Hussain's `overlaps_with`) | e.g. Mist Trail and Vernal Fall Footbridge |

The arrival and departure days may have hikes but don't need them; only the full days in
between must have at least one.

Example: Francesca's example `HikePlan` uses the trail ID `mist-trail` and the NPS numbers
(2.4 mi, 1,000 ft), so the Reviewer would send it back: unknown trail, and numbers that don't
match our data.

## The "up to 3 times" loop

The proposal says the Reviewer can send a plan back **up to 3 times**, then the user is told
what's still wrong. The Orchestrator (Vidhatri) owns the loop and counts the rounds. Rounds 1 to
3 may send back; the 4th review is final.

| `result.shared_verdict` | When |
|---|---|
| `approved` | No problems |
| `send_back` | Rounds 1 to 3, and the Planner can fix every problem |
| `escalate` | The 4th review still has problems, **or** a problem the Planner can't fix: no forecast yet / old data (`data_out_of_date`), or the booking isn't confirmed (`booking_not_confirmed`). These go straight to the user instead of using up rounds. |

`result.contract_fields(trip_id, plan_revision, now)` gives the shared `ReviewResult` (schema
2.0.0), with the reason filled in unless approved. `result.unresolved_summary()` is the
plain-words list for the user.

## Use

```python
from agents.reviewer import load_trail_facts, review

result = review(plan, reservation, safety_result, load_trail_facts(), round=1)
result.verdict  # "pass" or "send_back"
result.shared_verdict  # "approved", "send_back" or "escalate"
result.issues  # each has check_id, a plain-words message, the day and trail
ReviewResult(**result.contract_fields(plan.trip_id, plan.revision, now))
```

Inputs are the shared formats (`HikePlan`, `Reservation`, `SafetyResult`, schema 2.0.0 from #4),
read by field name. Tested with the real Pydantic objects: the safety result must have the same
`trip_id` and `plan_revision` as the plan.

## Tests

`tests/supriya/test_reviewer.py`: one good plan that passes, then one broken thing at a time
for every check, plus "never changes the plan", rounds, the user summary and the shared
formats.

## AI review (`ai_check.py`)

`review_with_ai(plan, reservation, safety, trails, round, runner=..., notes=...)` runs the
code checks above first. Only if they all pass, it asks the shared LLM runner (`llm/`, agent
`reviewer`, prompt `prompts/reviewer_check_v1.md`) for problems code can't see, such as gear
that doesn't fit the weather. Its points go into `Review.notes`, shown **beside** the plan.
They **never send the plan back**: the Planner's gear and times come from code, so it couldn't
act on them, and the Orchestrator's loop guard would stop the trip as "no progress" (#51
review). The verdict always comes from the code checks. Points that quote a number not in the
plan, contain a link or a made-up time, or claim someone was contacted are dropped, and so is
a badly formatted answer.

## Not done yet

- **Drive time between trailheads.** `hikes_overlap` only checks that hikes don't overlap; it
  doesn't add driving time yet (Hussain's driving-time tool).
- **Placeholder tool data.** `mcp:placeholder` also starts with `mcp:`. Vidhatri will make the
  Reviewer reject it outside test and demo mode (review on #17).
- **Gear list and reasons** aren't in the `HikePlan` format yet, so they can't be checked.
