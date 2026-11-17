"""The Availability Monitor: which openings are NEW for which watch?

`poll(watches, now)` looks at the current availability for every active watch and returns only
openings that were not open at the previous poll. It is called on a schedule (monitor/schedule.py)
and returns `Opening`s; the Orchestrator turns each into an `OpeningFound` event.

How "never alert twice" works: the state remembers every opening that is currently open, per watch.
  - An opening already open is not reported again (same watch, site and dates).
  - An opening that is no longer free is forgotten, so if it comes back it is a new opening with a
    new `first_seen_at`.
  - The first look at a watch and campground only learns what is already free (a baseline). A
    cancellation watcher should tell you when something OPENS, not list what is already open.
    `report_existing=True` turns that off.
  - If a campground cannot be read (source down, one month missing), nothing about it changes:
    no openings, nothing forgotten, and a "data may be out of date" warning. A failed look must
    never turn a free site into "gone" and then "new".
  - The state is saved BEFORE the openings are handed back, so a crash afterwards cannot cause a
    second alert (the price: an alert could be lost in that rare crash).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta

from schemas import Opening, Provenance, Watch

from .campsites import CampsiteInfo
from .core import candidate_runs, dedupe_key, site_ok
from .errors import SourceUnavailable
from .recgov_parser import SiteMonth
from .seen import OpenEntry, SeenStore
from .snapshot import Snapshot
from .source import AvailabilitySource


def _months(start: date, end: date) -> list[date]:
    """First day of every month that holds a night of [start, end)."""
    months, day = [], start.replace(day=1)
    last = (end - timedelta(days=1)).replace(day=1)
    while day <= last:
        months.append(day)
        day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    return months


class Monitor:
    def __init__(
        self,
        source: AvailabilitySource,
        campsites: Mapping[str, CampsiteInfo],
        store: SeenStore,
        report_existing: bool = False,
    ) -> None:
        self.source = source
        self.campsites = campsites
        self.store = store
        self.report_existing = report_existing
        self.warnings: list[str] = []  # about the last poll only

    def poll(self, watches: Sequence[Watch], now: datetime) -> list[Opening]:
        if now.tzinfo is None:
            raise ValueError("poll time needs a timezone")
        self.warnings = []
        state = self.store.load()
        found: list[Opening] = []
        for watch in watches:
            if not watch.active:
                continue
            for campground_id in watch.campground_ids:
                found += self._poll_campground(watch, campground_id, now, state)
        self.store.save(state)  # before handing anything back (see the module doc)
        return found

    # ---- one watch at one campground ---------------------------------------------------
    def _poll_campground(self, watch, campground_id, now, state) -> list[Opening]:
        try:
            snapshots = [
                self.source.fetch_snapshot(campground_id, month)
                for month in _months(watch.start_date, watch.end_date)
            ]
        except SourceUnavailable as err:
            self.warnings.append(
                f"data may be out of date: no answer for campground {campground_id} ({err})"
            )
            return []  # AvailabilityBlocked is not caught here: it must reach the caller

        free: dict[str, set[date]] = {}
        facts: dict[str, SiteMonth] = {}
        for snapshot in snapshots:
            for site in snapshot.month.sites:
                facts.setdefault(site.campsite_id, site)
                free.setdefault(site.campsite_id, set()).update(site.available_nights())
        free = {
            campsite_id: nights
            for campsite_id, nights in free.items()
            if site_ok(watch.filters, self._info(campsite_id, campground_id, facts))
        }

        current = {
            dedupe_key(watch.watch_id, campsite_id, start, end): (
                campsite_id,
                start,
                end,
            )
            for campsite_id, start, end in candidate_runs(
                free, watch.start_date, watch.end_date, watch.min_nights
            )
        }
        before = {
            key
            for key, entry in state.open.items()
            if entry.watch_id == watch.watch_id and entry.campground_id == campground_id
        }
        baseline_key = f"{watch.watch_id}|{campground_id}"
        first_look = baseline_key not in state.baselined

        for key in before - set(current):
            del state.open[key]  # taken again: if it returns, it is a new opening
        new = [key for key in current if key not in before]
        for key in new:
            state.open[key] = OpenEntry(watch.watch_id, campground_id, now)
        state.baselined.add(baseline_key)

        if first_look and not self.report_existing:
            return []
        provenance = self._provenance(snapshots)
        openings = []
        for key in new:
            campsite_id, start, end = current[key]
            info = self._info(campsite_id, campground_id, facts)
            openings.append(
                Opening(
                    opening_id=key,
                    watch_id=watch.watch_id,
                    campground_id=campground_id,
                    campsite_id=campsite_id,
                    site_name=info.site_name,
                    loop=info.loop or None,
                    site_type=info.site_type or None,
                    start_date=start,
                    end_date=end,
                    nights=(end - start).days,
                    first_seen_at=now,
                    provenance=provenance,
                )
            )
        return openings

    def _info(self, campsite_id: str, campground_id: int, facts) -> CampsiteInfo:
        """The table's facts, or what the answer itself says (unknown things stay unknown)."""
        known = self.campsites.get(campsite_id)
        if known is not None:
            return known
        site = facts[campsite_id]
        return CampsiteInfo(
            campsite_id=campsite_id,
            campground_id=campground_id,
            site_name=site.site,
            loop=site.loop,
            site_type=site.site_type,
            accessible=None,
            max_people=None,
            min_people=None,
            max_vehicle_length_ft=None,
            equipment=(),
        )

    @staticmethod
    def _provenance(snapshots: list[Snapshot]) -> Provenance:
        """As old as the oldest answer used, and labelled real or synthetic."""
        label = (
            "synthetic" if any(s.origin == "synthetic" for s in snapshots) else "real"
        )
        oldest = min(snapshots, key=lambda s: s.taken_at)
        return Provenance(
            source=f"{snapshots[0].source} [{label}]", fetched_at=oldest.taken_at
        )
