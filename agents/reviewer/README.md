# Reviewer

**Owner:** Supriya Patil · **Workstream:** Safety and ethics · **Due:** Fri Nov 20

The last check before the user sees a plan, like a teacher checking homework. It reads the
**whole** plan, and if something is wrong it **sends it back with reasons**. It **never fixes
the plan itself**: fixing is the Planner's job.

## What it checks

| Check | Sends back when | Why it matters |
|---|---|---|
| `booking_not_confirmed` | The user hasn't confirmed every booking detail | Project rule: no planning before the user confirms |
| `safety_missing` / `safety_wrong_plan` / `safety_flagged` | No safety check, a check for a different plan, or the check flagged it | Nothing unsafe reaches the user |
| `missing_day` | A full day at the park has no hikes | The plan should cover the whole stay |
| `day_outside_stay` / `duplicate_day` | A day is outside the booking dates, or listed twice | Plan doesn't match the booking |
| `empty_plan` | No hikes at all | |
| `unknown_trail` | A trail that isn't one of our 30 | We only plan trails we've checked |
| `wrong_park` | A trail in the other park from the campsite | Yosemite campsite, Acadia trail |
| `numbers_dont_match` | Distance or climb more than 2% off our trail data | Catches numbers an AI made up |
| `numbers_not_from_tool` | Hike numbers say they didn't come from a math tool (`mcp:...`) | Project rule: numbers come from tools, never an LLM |
| `wrong_date` | A hike listed on one day but starting on another | |
| `times_dont_add_up` | Start to return doesn't match the hike time (more than 5 min off) | A plan that contradicts itself |
| `hikes_overlap` | A hike starts before the previous one ends | Impossible plan |
| `repeated_trail` | The same trail twice in one trip | Boring, and probably a mistake |
| `same_path_twice` | Two trails on one day that share most of the same path (Hussain's `overlaps_with`) | e.g. Mist Trail and Vernal Fall Footbridge |

The arrival and departure days may have hikes but don't need them; only the full days in
between must have at least one.

Example: Francesca's example `HikePlan` uses the trail ID `mist-trail` and the NPS numbers
(2.4 mi, 1,000 ft), so the Reviewer would send it back: unknown trail, and numbers that don't
match our data.

## The "up to 3 times" loop

The proposal says the Reviewer can send a plan back **up to 3 times**, then the user is told
what's still wrong. The Orchestrator (Vidhatri) owns the loop and counts the rounds. The
Reviewer helps:

- `review(..., round=n)` records which round this is; `result.rounds_left` counts down.
- After the last round, `result.unresolved_summary()` gives the plain-words list to show
  the user.

## Use

```python
from agents.reviewer import load_trail_facts, review

result = review(plan, reservation, safety_result, load_trail_facts(), round=1)
result.verdict              # "pass" or "send_back"
result.issues               # each has check_id, a plain-words message, the day and trail
result.unresolved_summary() # for the user, after round 3
```

Inputs are the shared formats (`HikePlan`, `Reservation`, `SafetyResult` from #4), read by field
name. Tested with the real Pydantic objects.

## Tests

`tests/supriya/test_reviewer.py`: one good plan that passes, then one broken thing at a time
for every check, plus "never changes the plan", rounds, the user summary and the shared
formats.

## Not done yet

- **AI review.** The proposal says the Reviewer uses AI to look for problems (for example, an
  explanation that doesn't match the numbers, or a missing gear list). That needs the shared
  AI wrapper (`llm/`). The code checks above run first either way.
- **Drive time between trailheads.** `hikes_overlap` only checks that hikes don't overlap; it
  doesn't add driving time yet (Hussain's driving-time tool).
- **Plan versions.** `SafetyResult.plan_id` is matched to `HikePlan.trip_id`, but a revised plan
  keeps the same `trip_id`. So the Reviewer can't tell whether the safety check ran on the
  *latest* version. A plan version number in the shared format would fix this (to discuss
  with Francesca).
- **Gear list and reasons** aren't in the `HikePlan` format yet, so they can't be checked.
