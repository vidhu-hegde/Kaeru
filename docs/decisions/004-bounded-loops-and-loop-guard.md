# 004 — Every loop is bounded, three ways

**Owner:** Vidhatri · **Status:** accepted · **Code:** `orchestrator/guard.py`, `graph.py`

## Decision
1. **Counters for the expected loops.** The Reviewer may send a plan back at most
   `MAX_SEND_BACKS = 3` times (the 4th review is final: approve or escalate). Safety may send the
   plan back to the Planner at most `MAX_SAFETY_REPLANS = 3` times.
2. **A guard for the unexpected ones** (`guard.check`, a pure function over the step history): the
   Planner returning the same plan again ("no progress"), two agents alternating with unchanged
   output ("ping-pong"), or too many steps in total.
3. **LangGraph's `recursion_limit`** as a last backstop.

Stale data (`data_fresh`) is **not** looped: the Planner cannot fix it, so the user is told at once.

## Why three layers
The counters prove the intended loops end. The guard catches a Planner that ignores feedback,
which no counter sees. The recursion limit protects against a bug in both.

## Consequences
Every stop becomes an `Escalation` with plain-words text and `resume_to` options, never a crash
or a silent continue.
