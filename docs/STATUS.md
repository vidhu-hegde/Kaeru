# Status

One line per phase per workstream: date, phase, state, evidence.

## Monitor and alerts (Francesca)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 0 Setup | done | `.venv` on Python 3.13; packages added to requirements.txt; `python -m pytest tests/francesca -q` green |

## Safety and ethics (Supriya)

| Date | Phase | State | Evidence |
|---|---|---|---|
| 2026-11-11 | 1 Safety rules with thresholds | done | #9 merged: `agents/safety/RULES.md`, 13 rules with sources and data requests |
| 2026-11-12 | 2 40 test trips | in review | #10: 16 safe and 24 unsafe after the review swap; `tests/supriya/test_safety_trips.py` green |
| 2026-11-12 | 3 Safety Checker | in review | #11: `python -m agents.safety.evaluate` scores 40 of 40; 253 tests pass with #10; handles no forecast |
| 2026-11-12 | 4 Check-in Monitor | done | #12 merged; 10 timed check-in tests: 10 of 10 correct, 0 false alerts. Follow-ups in #27 (alert by sunset) |
| 2026-11-12 | 5 Reviewer | done | #13 merged; schema 2.0.0 follow-up in #26 (merge right after #4) |
| 2026-11-12 | 6 Off-route check | done | #14 merged; 2 simulated GPS hikes, wrong turn found, normal hike quiet |
| 2026-11-12 | 7 Prompt-injection test set | in review | #15 (approved by Sahana): 10 emails and scorer; run waits for the Confirmation Reader |
| 2026-11-12 | 8 Prompts for safety AI parts | waiting | branch `supriya/prompts`; waits for the LLM runner (#23) |
| 2026-11-12 | 9 Report section | draft | `docs/report/safety_ethics.md` Rev 0 (local) |
