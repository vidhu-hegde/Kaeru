# Availability Monitor

Finds campsite openings that match a Watch and reports each one once. It reads availability
through the `AvailabilitySource` interface; today that is **replay of saved answers**, not live
(docs/decisions/006-availability-source.md).

```bash
# replay the real answers of 13 Nov plus one made-up cancellation (labelled synthetic)
python -m monitor --replay data/snapshots --inject-cancellation 100 2026-11-20 2026-11-22
```

Prints the polls, one `Opening:` line and one `Event:` line (the `OpeningFound` event the
Orchestrator would get). Nothing is written to `data/snapshots/` and nothing is sent.

| File | Job |
|---|---|
| `core.py` | Pure rules: runs of free nights, the dedupe key, watch filters |
| `monitor.py` | `Monitor.poll(watches, now)` -> new `Opening`s only |
| `seen.py` | What was already reported (memory or JSON file, survives a restart) |
| `schedule.py` | Poll every N minutes on a clock we control; skips missed ticks; stops on a block |
| `inject.py` | Make a labelled synthetic cancellation from a real snapshot |
| `replay_check.py` | The "Availability replay" row of `python -m eval.run_all`: 20 made-up cancellations on the real saved answers, each must alert exactly once (`python -m monitor.replay_check`) |
| `source.py`, `repository.py`, `snapshot.py` | The saved answers (Phase 3) |
| `adapter.py` | Fits the Monitor to the Orchestrator's port and turns our block into theirs |
| `campsites.py` | Site facts for the filters, from `data/clean/campsites.csv` |

## Rules that decide behaviour
- **An opening** = a run of consecutive free nights at one site, cut to the watch's dates, at
  least `min_nights` long. Its id is `watch|site|start|end`.
- **Reported once.** An opening already open is not reported again. If the site is taken and
  later free again, it is a new opening with a new `first_seen_at`.
- **First look is a baseline.** The first poll of a watch at a campground only learns what is
  already free. `report_existing=True` reports it instead.
- **An opening that grows** (a neighbouring night frees up) has new dates, so it is reported
  again: it is a better opening.
- **Failure never changes state.** If a campground cannot be read (any month of the watch), no
  openings, nothing forgotten, and a "data may be out of date" warning in `monitor.warnings`.
- **Blocked** (`AvailabilityBlocked`): the poll stops, state is unchanged, the Orchestrator pauses
  the watches and tells the user.
- **Unknown facts never match a filter.** A site whose size or equipment we do not know is not
  offered to a watch that filters on it.
- **Saved before handed over.** State is saved before openings are returned, so a crash cannot
  cause a second alert. Cost: in that rare crash an alert could be lost.
- **Labelled.** Every Opening's provenance says `[real]` or `[synthetic]` and carries the time of
  the answer it came from.
