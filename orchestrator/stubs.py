"""The 10 stub agents: same interfaces as the real agents, fixed answers on fake data.

They let the whole graph run end to end before every owner's agent exists (planning doc:
"graph skeleton with 10 stub agents that runs end to end on fake data"), and they are
scriptable so tests can force the interesting paths: a flagged plan, a Reviewer that sends the
plan back, a source that is down, a Planner that never improves.

A stub never makes a network call and never uses an LLM.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any

from agents.intake.models import IntakeResult
from schemas import (
    Alert,
    CheckIn,
    Conditions,
    ConfirmationResult,
    ConfirmedFields,
    Contact,
    HikePlan,
    Opening,
    Provenance,
    Reservation,
    ReviewResult,
    SafetyResult,
    UserProfile,
    Watch,
)

from . import fakes
from .agents import Agents, DataUnavailable, PlannerRequest
from .models import ContactRef


class StubIntake:
    def __init__(
        self,
        profile: UserProfile | None = None,
        watch: Watch | None = None,
        contacts: Sequence[Contact] | None = None,
        adopt_user: bool = True,  # False: answer for the fixed fake user, whoever asks
    ) -> None:
        self.adopt_user = adopt_user
        self.profile = profile or fakes.make_profile()
        self.watch = watch or fakes.make_watch()
        self.contacts = tuple(fakes.make_contacts(1) if contacts is None else contacts)
        self.messages: list[str] = []
        self.user_ids: list[str | None] = []
        self.forgotten: list[str] = []
        self.cleanups = 0

    def forget(self, trip_id: str) -> None:
        self.forgotten.append(trip_id)

    def forget_unfinished(self) -> int:
        self.cleanups += 1
        return 0

    def handle(
        self, trip_id: str, message: str, user_id: str | None = None
    ) -> IntakeResult:
        self.messages.append(message)
        self.user_ids.append(user_id)
        profile, contacts = self.profile, self.contacts
        if self.adopt_user and user_id is not None and user_id != profile.user_id:
            # Make the fake answers belong to whoever is talking, as the real Intake does. Contact
            # IDs get the user's ID in front, so two users never share one.
            profile = profile.model_copy(update={"user_id": user_id})
            contacts = tuple(
                c.model_copy(
                    update={
                        "user_id": user_id,
                        "contact_id": f"{user_id}-{c.contact_id}",
                    }
                )
                for c in contacts
            )
        return IntakeResult(
            reply="Thanks! Your profile and campsite watch are saved.",
            complete=True,
            profile=profile,
            contacts=contacts,
            watch=self.watch,
        )


class StubMonitor:
    """Returns the openings it was given, once each (the real one dedupes per opening_id)."""

    def __init__(self, openings: Sequence[Opening] = ()) -> None:
        self._pending = list(openings)

    def poll(self, watches: Sequence[Watch], now: datetime) -> list[Opening]:
        ids = {w.watch_id for w in watches}
        found = [o for o in self._pending if o.watch_id in ids]
        self._pending = [o for o in self._pending if o not in found]
        return found


class StubNotifier:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[Alert] = []
        self.fail = fail

    def notify_opening(self, opening: Opening, watch: Watch, now: datetime) -> Alert:
        if self.fail:
            raise RuntimeError("SMS provider is down")
        link = f"https://www.recreation.gov/camping/campsites/{opening.campsite_id}"
        alert = Alert(
            alert_id=f"alert-{len(self.sent) + 1}",
            kind="campsite_opening",
            recipient_ref=watch.contact_ref,
            channel="console",
            body=f"{opening.site_name} is open {opening.start_date}-{opening.end_date}. Book: {link}",
            link=link,
            related_id=opening.opening_id,
            # An opening that was taken and then freed again has the same opening_id but a new
            # first_seen_at: it is a new opening and alerts again (Francesca, #44).
            idempotency_key=f"{opening.opening_id}|{opening.first_seen_at.isoformat()}",
            created_at=now,
            provenance=fakes.prov("stub notifier", now),
        )
        self.sent.append(alert)
        return alert


class StubReader:
    """Reads the fake booking email. `result` can be set to force any outcome."""

    def __init__(self, result: ConfirmationResult | None = None) -> None:
        self.result = result
        self.seen: list[str] = []

    def read(self, trip_id: str, email_text: str, now: datetime) -> ConfirmationResult:
        self.seen.append(email_text)
        if self.result is not None:
            return self.result
        r = fakes.make_reservation(trip_id, confirmed=())
        return ConfirmationResult(
            trip_id=trip_id,
            provenance=Provenance(source="confirmation reader", fetched_at=now),
            status="ok",
            fields=ConfirmedFields(
                confirmation_no=r.confirmation_no,
                campground_id=r.campground_id,
                site_name=r.site_name,
                arrival_date=r.arrival_date,
                departure_date=r.departure_date,
                party_size=r.party_size,
            ),
            source_text={
                name: f"{name}: {getattr(r, name)}" for name in Reservation.CONFIRMABLE
            },
            message="Read all six fields from the email.",
        )


class StubConditions:
    def __init__(
        self, storm: bool = False, down: bool = False, at: datetime | None = None
    ) -> None:
        self.storm = storm
        self.down = down
        self.at = at
        self.calls: list[tuple[str, date]] = []

    def get(self, park_code: str, day: date, now: datetime) -> Conditions:
        self.calls.append((park_code, day))
        if self.down:
            raise DataUnavailable("NWS API is not answering")
        return fakes.make_conditions(day, park_code, self.at or now, self.storm)


class StubPlanner:
    """Plans one hike per day on the stay's full days. `plans` scripts a different plan for
    each call (used to force a Planner that never improves, or one that fixes things)."""

    def __init__(
        self, plans: Sequence[Callable[[PlannerRequest], HikePlan]] = ()
    ) -> None:
        self._scripted = list(plans)
        self.requests: list[PlannerRequest] = []

    def plan(self, request: PlannerRequest) -> HikePlan:
        self.requests.append(request)
        if self._scripted:
            return self._scripted.pop(0)(request)
        days = (request.reservation.arrival_date, request.reservation.departure_date)
        full_days = (date.fromordinal(days[0].toordinal() + 1),)
        return fakes.make_plan(
            request.trip_id,
            request.revision,
            days=full_days,
            trail_index=request.revision - 1,
            start_hour=7
            + request.revision,  # a different time each revision: a real change
        )


class StubSafety:
    """`script` is a list of rule-id tuples to flag, one per call ((), means pass)."""

    def __init__(self, script: Sequence[tuple[str, ...]] = ()) -> None:
        self._script = list(script)
        self.calls = 0

    def check(
        self,
        plan: HikePlan,
        conditions: Sequence[Conditions],
        profile: UserProfile,
        now: datetime,
    ) -> SafetyResult:
        self.calls += 1
        flag = self._script.pop(0) if self._script else ()
        return fakes.make_safety(plan, flag)


class StubReviewer:
    """`script` is a list of reasons: None approves, a string sends the plan back with it."""

    def __init__(self, script: Sequence[str | None] = ()) -> None:
        self._script = list(script)
        self.rounds: list[int] = []

    def review(
        self,
        plan: HikePlan,
        reservation: Reservation,
        safety: SafetyResult,
        round_number: int,
        now: datetime,
    ) -> ReviewResult:
        self.rounds.append(round_number)
        reason = self._script.pop(0) if self._script else None
        verdict: Any = "approved"
        if reason is not None:
            verdict = "send_back" if round_number <= 3 else "escalate"
        return ReviewResult(
            trip_id=plan.trip_id,
            plan_revision=plan.revision,
            verdict=verdict,
            reason=reason,
            round_number=round_number,
            provenance=fakes.prov("stub reviewer", now),
        )


class StubCheckIn:
    def __init__(self) -> None:
        self.started: dict[str, CheckIn] = {}
        self.forgotten: list[str] = []
        self.changes: list[
            CheckIn
        ] = []  # tests put the check-ins `tick` should report here

    def _make(
        self,
        trip_id: str,
        hike_ref: str,
        expected: datetime,
        status: str,
        now: datetime,
        at: datetime | None = None,
    ) -> CheckIn:
        return CheckIn(
            trip_id=trip_id,
            hike_ref=hike_ref,
            expected_return_at=expected,
            grace_minutes=60,
            status=status,  # type: ignore[arg-type]
            checked_in_at=at,
            provenance=fakes.prov("stub check-in", now),
        )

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
        if not contacts:
            raise ValueError("add an emergency contact before starting a hike")
        rec = self._make(trip_id, hike_ref, expected_return_at, "pending", now)
        self.started[hike_ref] = rec
        return rec

    def check_in(self, trip_id: str, hike_ref: str, now: datetime) -> CheckIn:
        old = self.started[hike_ref]
        rec = self._make(
            old.trip_id, hike_ref, old.expected_return_at, "checked_in", now, now
        )
        self.started[hike_ref] = rec
        return rec

    def extend(
        self,
        trip_id: str,
        hike_ref: str,
        new_expected_return_at: datetime,
        now: datetime,
    ) -> CheckIn:
        old = self.started[hike_ref]
        rec = self._make(old.trip_id, hike_ref, new_expected_return_at, "pending", now)
        self.started[hike_ref] = rec
        return rec

    def tick(self, now: datetime) -> list[CheckIn]:
        changed, self.changes = self.changes, []
        return changed

    def forget_trip(self, trip_id: str) -> int:
        gone = [k for k, v in self.started.items() if v.trip_id == trip_id]
        for k in gone:
            del self.started[k]
        self.forgotten.append(trip_id)
        return len(gone)


def make_stub_agents(**overrides: Any) -> Agents:
    """All 10 roles as stubs. Pass e.g. `planner=StubPlanner([...])` to change one."""
    parts: dict[str, Any] = {
        "intake": StubIntake(),
        "monitor": StubMonitor(),
        "notifier": StubNotifier(),
        "reader": StubReader(),
        "conditions": StubConditions(),
        "planner": StubPlanner(),
        "safety": StubSafety(),
        "reviewer": StubReviewer(),
        "checkin": StubCheckIn(),
    }
    parts.update(overrides)
    return Agents(**parts)
