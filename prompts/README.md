# Prompts

Every prompt the app sends to the language model lives here as its own file (CLAUDE.md).

## Rules

- **One file per version:** `name_v1.md`, `name_v2.md`. Once a version has been used in a test run,
  don't edit it: copy it to the next version and change that. Test results can then say exactly
  which prompt they used.
- **Each file says:** who owns it, which code uses it, model settings, what the model sees (and
  what it must never see), the system prompt, the user template, and a good and bad example.
- **Every prompt has a code check after the call.** If the answer fails the check, the app uses a
  fixed template instead, so a bad or missing answer never changes a decision or stops an alert.

## Files

| File | Used by (code) | Runner agent | Owner | Code check |
|---|---|---|---|---|
| `safety_explanation_v1.md` | `agents/safety/ai_text.py` `explain_with_ai` | `safety_explainer` | Supriya | `check_text` |
| `late_hiker_alert_v1.md` | `agents/checkin/ai_alert.py` `AIAlertWriter` | `checkin_messenger` | Supriya | `check_text` with required facts |
| `reviewer_check_v1.md` | `agents/reviewer/ai_check.py` `review_with_ai` | `reviewer` | Supriya | `parse_reviewer_problems` |

All three go through the shared LLM runner (`llm/runner.py`). Load a system prompt with
`agents.safety.text_guard.load_prompt("<file name without .md>")`: it returns the `## System`
section. Without a runner (or when the model fails), the fixed templates are used.

## The code check (`agents/safety/text_guard.py`)

It rejects an answer that:
- uses a **number or time not in the facts** it was given (CLAUDE.md: numbers come from code).
  Times are compared with their am/pm, and number words ("twelve", "noon") count too;
- **claims someone was contacted, notified or informed** ("we've notified", "rescue was
  contacted"); saying nobody was contacted is fine;
- talks about **rescue** that the facts don't mention ("The rangers know", "Search and rescue is
  on the way", "Help is coming");
- contains a **link** (links are built by code from IDs);
- is **too long**, or leaves out a **required fact** (e.g. the planned return time in an alert).

Other teams are welcome to use it for their prompts.
