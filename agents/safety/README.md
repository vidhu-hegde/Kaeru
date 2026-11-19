# Safety Checker

**Owner:** Supriya Patil · **Workstream:** Safety and ethics · **Due:** Tue Nov 17

Checks a hike plan against the fixed rules in [`RULES.md`](RULES.md). **Code decides pass or
flag; no LLM is involved in the decision.** Every result records the numbers it used, so the
explanation and the Reviewer can cite them.

## Use

```python
from agents.safety import Profile, check_plan, explain, load_trails, warnings_text

trails = load_trails()  # data/clean/trails.csv
check = check_plan(
    plan.days,  # HikePlan.days (schemas) or agents.safety.plan.HikeDay
    {c.date: c for c in conditions},  # one Conditions per hike date
    Profile("good", "monthly", 8, 800),  # from the user's profile (Intake Q12-Q15)
    trails,
    checked_at,  # now, with a time zone
)
check.status  # "pass" or "flag"
check.flags  # e.g. ["storm_window"]
explain(check)  # plain words, or None when it passed
warnings_text(
    check
)  # notes to show even when it passed (e.g. icy: wear traction spikes), or None
SafetyResult(
    **check.contract_fields(plan.trip_id, plan.revision, explain(check), checked_at)
)
```

- Inputs are read **by field name**, so the shared formats from `schemas/` (PR #4) work
  directly. Checked against Francesca's `HikePlan` and `Conditions` fixtures: the result
  validates as a `SafetyResult`.
- Until the shared formats are merged, `agents/safety/plan.py` has small stand-ins with the
  same field names.
- A day with **no Conditions**, or with **no forecast yet** (`forecast_available` False, more
  than about 7 days ahead), is flagged (`data_fresh`), never passed. The weather rules record
  `unknown` instead of crashing.
- `check.planner_can_fix` is False when the only way to fix a flag is newer data (`data_fresh`).
  The Orchestrator then tells the user "data may be out of date" instead of using review rounds.
- An **unknown `trail_id`** raises `ValueError`, on purpose: the Planner may only use our 30
  curated trails. The Orchestrator catches it and escalates (review on #11).
- `contract_fields(trip_id, plan_revision, ...)` matches `SafetyResult` in schema 2.0.0 (#4).

## Score it on the 40 test trips

```bash
python -m agents.safety.evaluate                       # needs data/clean/trails.csv (PR #7, #8)
python -m agents.safety.evaluate --trails <path>       # before those are merged
```

Prints one line per trip and the proposal numbers. Current result: **40 of 40 right**, 100% of
unsafe trips caught, 0% of safe trips wrongly blocked. That is expected while the trips and the
code follow the same rules; the real test is plans from the Planner (Nov 26).

## Files

| File | What it does |
|---|---|
| `RULES.md` | The rules in plain words, with thresholds and sources |
| `rules.py` | One function per rule, plus the thresholds and the fitness ladder |
| `checker.py` | `check_plan`: runs every rule on every hike and day |
| `trails.py` | Reads the trail facts the rules need from `trails.csv` |
| `explain.py` | Plain-words explanation of each flag, from fixed templates |
| `plan.py` | Stand-ins for the shared formats, and the reader for the test trips |
| `evaluate.py` | Scores the checker on `eval/safety_trips/trips.json` |

Tests: `tests/supriya/` (`python -m pytest tests/supriya -q`). Each rule is tested on both
sides of its threshold, including the three cases the 40 trips don't cover (heat at 103 °F on a
short walk, an iron-rung trail for someone who rarely hikes, a closure that has ended).

## Not done yet

- **LLM explanation.** `ai_text.explain_with_ai(check, runner)` asks the shared runner
  (`llm/`, agent `safety_explainer`, prompt `prompts/safety_explanation_v1.md`) to reword the
  template. The answer is used only if it passes `text_guard.check_text` (numbers only from
  the facts, no links, no "someone was contacted", at most 900 characters); otherwise, or
  with no runner, the template in `explain.py` is shown. The LLM gets only the failed rule
  results and their numbers (CLAUDE.md, context management), never the user's contacts or
  location, and it can never change pass or flag.
- **Reviewer** and **Check-in Monitor** (due Fri Nov 20).
- Data requests D3 (access roads) and D4 (shared profile) in `RULES.md`. D2 (hourly forecast) and D5 (tides) are done.
