# 003 — The trip lifecycle is a finite state machine

**Owner:** Vidhatri · **Status:** accepted · **Code:** `orchestrator/status.py`

## Decision
A trip has exactly one `TripStatus`. `TRANSITIONS` lists every legal move; anything else raises
`InvalidTransition`. Graph nodes move a trip only through `_Path.to()`, which checks the table.

Properties the tests enforce: every status has a route; nothing is unreachable; every
non-terminal status can reach a terminal one; **planning cannot start from
`awaiting_confirmation`** (only from `confirmed`); a plan reaches `plan_ready` only through
`review`; a random-operations fuzz test never produces an illegal transition.

`escalated` is the "stop and ask the user" state. Each escalation names the statuses the trip
may resume to, so the user's answer is also checked against the table.

## Consequences
Adding a status means editing the table, the routing table and the tests together. That is the
point: the app's behaviour is reviewable in one file.
