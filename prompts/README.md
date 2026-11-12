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

| File | Used by | Owner | Code check |
|---|---|---|---|
| `safety_explanation_v1.md` | Safety Checker: explains a flag in plain words | Supriya | `agents/safety/text_guard.py` `check_text` |
| `late_hiker_alert_v1.md` | Check-in Monitor: the text to an emergency contact | Supriya | `check_text` with required facts |
| `reviewer_check_v1.md` | Reviewer: problems code can't see | Supriya | `parse_reviewer_problems` |

All three are waiting for the shared LLM runner (`llm/`). Until then the fixed templates are used.

## The code check (`agents/safety/text_guard.py`)

It rejects an answer that:
- uses a **number or time not in the facts** it was given (CLAUDE.md: numbers come from code);
- **claims someone was contacted or notified** (the app never contacts rescue);
- contains a **link** (links are built by code from IDs);
- is **too long**, or leaves out a **required fact** (e.g. the planned return time in an alert).

Other teams are welcome to use it for their prompts.
