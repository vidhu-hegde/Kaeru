"""Adapters: plug the REAL agents that already exist into the Orchestrator's ports.

Each adapter is thin: it translates between the Orchestrator's port and the owner's code,
and does nothing else. The owner's folder is never edited (CLAUDE.md). Where an owner's code
has not caught up with a shared-format change yet, the adapter bridges it and says so, so the
gap is visible and can be deleted later.

Available now: Reviewer (Supriya, #13 and #26), Check-in Monitor (Supriya, #12) and Safety Checker
(Supriya, #11). The Planner, Reader, Conditions and Notifier already match their ports and are
plugged in directly (app/wiring.py).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from agents.checkin import CheckInMonitor, CheckInRecord, HikeDetails
from agents.checkin import Contact as CheckInContact
from agents.reviewer import TrailFacts, load_trail_facts, review
from agents.safety import Profile as SafetyProfile
from agents.safety import Trail, check_plan, explain, load_trails
from schemas import (
    CheckIn,
    Conditions,
    HikePlan,
    Reservation,
    ReviewResult,
    SafetyResult,
    UserProfile,
)
from schemas.base import Provenance

from .models import ContactRef


class ReviewerAdapter:
    """The real Reviewer behind the ReviewerAgent port (it reads schema 2.0.0 since #26)."""

    def __init__(self, trails: Mapping[str, TrailFacts] | None = None) -> None:
        self.trails = dict(trails) if trails is not None else load_trail_facts()

    def review(
        self,
        plan: HikePlan,
        reservation: Reservation,
        safety: SafetyResult,
        round_number: int,
        now: datetime,
    ) -> ReviewResult:
        result = review(plan, reservation, safety, self.trails, round=round_number)
        # The Reviewer decides approved / send_back / escalate (round 4, or a problem the
        # Planner cannot fix) and writes the reason; we only stamp the provenance.
        fields = result.contract_fields(plan.trip_id, plan.revision, now)
        fields["provenance"] = Provenance(source="reviewer agent", fetched_at=now)
        return ReviewResult(**fields)


class SafetyAdapter:
    """The real Safety Checker behind the SafetyCheckerAgent port.

    The rules decide pass or flag; the words come from `explain`, which is templated (the AI
    wording is a separate switch in Supriya's folder). A day with no Conditions is flagged, never
    passed.
    """

    def __init__(self, trails: Mapping[str, Trail] | None = None) -> None:
        self.trails = dict(trails) if trails is not None else load_trails()

    def check(
        self,
        plan: HikePlan,
        conditions: Sequence[Conditions],
        profile: UserProfile,
        now: datetime,
    ) -> SafetyResult:
        checked = check_plan(
            plan.days,
            {c.date: c for c in conditions},
            SafetyProfile(
                profile.fitness_level,
                profile.experience,
                profile.recent_longest_miles,
                profile.recent_climb_ft,
            ),
            self.trails,
            now,
        )
        names = {
            t.trail_id: t.name for t in self.trails.values()
        }  # "Bar Island Trail", not the ID
        return SafetyResult(
            **checked.contract_fields(  # type: ignore[arg-type]
                plan.trip_id, plan.revision, explain(checked, names), now
            )
        )


class CheckInAdapter:
    """The real Check-in Monitor behind the CheckInPort."""

    def __init__(self, monitor: CheckInMonitor) -> None:
        self.monitor = monitor

    # The Monitor finds a check-in by one key. A hike_ref is only "date|trail", so two people on
    # the same trail the same day would share it: the second could not start their hike and the
    # first one's "I'm back" would answer for both. The key is the trip AND the hike_ref.
    @staticmethod
    def _key(trip_id: str, hike_ref: str) -> str:
        return f"{trip_id}|{hike_ref}"

    @staticmethod
    def _to_check_in(record: CheckInRecord, now: datetime) -> CheckIn:
        fields = record.contract_fields(now)
        fields["hike_ref"] = record.hike_ref.removeprefix(f"{record.trip_id}|")
        return CheckIn(**fields)  # type: ignore[arg-type]

    def start_hike(
        self,
        *,
        trip_id: str,
        hike_ref: str,
        hiker_ref: str,
        expected_return_at: datetime,
        contacts: Sequence[ContactRef],
        hiker_name: str,
        trail_name: str,
        park_name: str,
        trailhead: str,
        start_time: datetime,
        sunset: datetime,
        now: datetime,
    ) -> CheckIn:
        record = self.monitor.start_hike(
            trip_id=trip_id,
            hike_ref=self._key(trip_id, hike_ref),
            hiker_ref=hiker_ref,
            expected_return_at=expected_return_at,
            contacts=[CheckInContact(c.contact_id, c.name) for c in contacts],
            details=HikeDetails(
                hiker_name, trail_name, park_name, trailhead, start_time
            ),
            now=now,
            sunset=sunset,
        )
        return self._to_check_in(record, now)

    def check_in(self, trip_id: str, hike_ref: str, now: datetime) -> CheckIn:
        record = self.monitor.check_in(self._key(trip_id, hike_ref), now)
        return self._to_check_in(record, now)

    def extend(
        self,
        trip_id: str,
        hike_ref: str,
        new_expected_return_at: datetime,
        now: datetime,
    ) -> CheckIn:
        record = self.monitor.extend(
            self._key(trip_id, hike_ref), new_expected_return_at, now
        )
        return self._to_check_in(record, now)

    def tick(self, now: datetime) -> list[CheckIn]:
        return [self._to_check_in(r, now) for r in self.monitor.tick(now)]

    def forget_trip(self, trip_id: str) -> int:
        return self.monitor.forget_trip(trip_id)
