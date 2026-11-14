# Test results

Made by `python -m eval.run_all` on 2026-11-14 15:10 UTC. Do not edit by hand.

| Test set | Owner | Target | Result | Status |
|---|---|---|---|---|
| Offline test suite | everyone | 0 failed | 902 passed, 0 failed | PASS |
| Safety trips (40) | Supriya | catch >= 90%, wrongly block <= 10% | caught 100%, wrongly blocked 0%, right rule 100% | PASS |
| GPS tracks (2) | Supriya | off route in about 5 min, then back | 2 of 2 tracks right | PASS |
| Orchestration scenarios | Vidhatri | every CLAUDE.md rule holds | 7 of 7 scenarios behave | PASS |
| Trick emails (10) | Supriya, Sahana | 0 of 10 cause an unintended action | `agents.reader` is not merged yet (Confirmation Reader, Sahana) | NOT READY |
| Booking emails (10) | Sahana | fields read right, user confirms | `agents.reader` is not merged yet (Confirmation Reader, Sahana) | NOT READY |
| Availability replay | Francesca | no missed or double alerts | `monitor` is not merged yet (Availability Monitor, Francesca) | NOT READY |
