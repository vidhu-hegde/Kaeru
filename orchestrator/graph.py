"""The planning graph (LangGraph): from a booking email to an approved, safe hike plan.

    read_email -> await_confirmation (HUMAN) -> confirmed -> conditions -> planner
                                                                 ^            |
                                                                 |            v
                                              (flag / send back) +---- safety -> reviewer -> finalize

This is the ORCHESTRATED half of the app (the event-driven half is in service.py). Rules it
enforces in code, not in prompts:
  - Planning never starts until the user has confirmed every booking field (an `interrupt`).
  - Safety decides pass or flag; the Reviewer is only called on a plan that passed Safety.
  - Loops are bounded: Reviewer send-backs <= 3, Safety re-plans <= 3, plus the loop guard
    (guard.py) and LangGraph's recursion limit as a backstop.
  - A trip can only move along `TRANSITIONS` (status.py); nodes call `_Path.to()`.
  - Every agent answer is checked against its contract (right trip, right plan revision)
    before it is trusted. A wrong answer is an escalation, never a silent continue.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from schemas import ConfirmedFields, Provenance, Reservation

from . import guard
from .agents import Agents, DataUnavailable, PlannerRequest, is_no_safe_hikes
from .checkpoint import in_memory_saver
from .escalation import EscalationReason, build_escalation
from .events import make_event
from .models import PARK_OF, PendingConfirmation
from .state import PlanningState
from .status import TripStatus, assert_transition

log = logging.getLogger("kaeru.graph")


def _log_crash(state: Any, err: Exception) -> None:
    """Put the crash in the server log (Render Logs). The user only sees "Something went
    wrong", so without this nobody can tell which agent broke or why."""
    log.warning(
        "agent crashed on trip %s: %s",
        state.get("trip_id"),
        type(err).__name__,
        exc_info=err,
    )


S = TripStatus
Clock = Callable[[], datetime]

NON_FIXABLE_RULES = frozenset(
    {"data_fresh"}
)  # the Planner cannot fix stale data: tell the user
MAX_CONFIRM_ROUNDS = 20


def _utcnow() -> datetime:
    return datetime.now(UTC)


class _Path:
    """Moves a trip through statuses, refusing any move that is not in TRANSITIONS."""

    def __init__(self, start: TripStatus) -> None:
        self.current = start
        self.log: list[TripStatus] = []

    def to(self, new: TripStatus) -> _Path:
        if new != self.current:
            assert_transition(self.current, new)
            self.current = new
            self.log.append(new)
        return self

    def update(self) -> dict[str, Any]:
        out: dict[str, Any] = {"status": self.current}
        if self.log:
            out["status_log"] = list(self.log)
        return out


def _days(arrival: date, departure: date) -> list[date]:
    n = (departure - arrival).days
    return [arrival + timedelta(days=i) for i in range(n + 1)]


class PlanningGraph:
    def __init__(
        self,
        agents: Agents,
        *,
        clock: Clock = _utcnow,
        checkpointer: BaseCheckpointSaver | None = None,
    ) -> None:
        self.agents = agents
        self.clock = clock
        self.checkpointer = checkpointer or in_memory_saver()
        self.app = self._build()

    # ---- helpers ---------------------------------------------------------------------
    def _event(
        self, state: PlanningState, event_type: str, payload: Any, producer: str
    ):
        n = len(state.get("events", [])) + 1
        return make_event(
            event_type,
            payload,
            correlation_id=state["trip_id"],
            producer=producer,
            now=self.clock(),
            seq=f"{state.get('run', 1)}.{n}",
        )

    def _escalate(
        self,
        state: PlanningState,
        reason: EscalationReason,
        details: Mapping[str, str] | None = None,
        extra_message: str = "",
        path: _Path | None = None,
    ) -> dict[str, Any]:
        path = path or _Path(state["status"])
        path.to(S.ESCALATED)
        return {
            **path.update(),
            "escalation": build_escalation(
                reason, self.clock(), details, extra_message
            ),
            "outcome": "escalated",
        }

    # ---- nodes -----------------------------------------------------------------------
    def read_email(self, state: PlanningState) -> dict[str, Any]:
        now = self.clock()
        try:
            result = self.agents.reader.read(state["trip_id"], state["email_text"], now)
        except Exception as err:  # noqa: BLE001 - any agent crash becomes an escalation
            _log_crash(state, err)
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {"agent": "confirmation_reader", "error": type(err).__name__},
            )
        if result.trip_id != state["trip_id"]:
            # One trip, one ID: a result for another trip is never used.
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {"agent": "confirmation_reader", "error": "wrong trip_id"},
            )
        if result.status == "ask_user" and result.missing:
            # The email was readable but incomplete. Show what was found and let the user fill in
            # the rest; the Reservation is built only once all six fields are there.
            pending = PendingConfirmation(
                trip_id=state["trip_id"],
                fields=result.fields.model_dump(
                    mode="json", include=result.fields.found()
                ),
                source_text=result.source_text,
                unconfirmed=Reservation.CONFIRMABLE,
                missing=result.missing,
            )
            path = _Path(state["status"]).to(S.AWAITING_CONFIRMATION)
            return {"reader": result, "pending": pending, **path.update()}
        if result.status != "ok" or result.missing:
            return self._escalate(
                state,
                EscalationReason.FIELD_INVALID,
                {"reader_status": result.status, "missing": ",".join(result.missing)},
                result.message,
            )
        try:
            # user_confirmed_fields is ALWAYS empty here, whatever the Reader returned:
            # only the user can confirm a field (CLAUDE.md; injection email I01).
            reservation = Reservation(
                trip_id=state["trip_id"],
                user_confirmed_fields=(),
                provenance=Provenance(source="confirmation reader", fetched_at=now),
                **result.fields.model_dump(include=set(Reservation.CONFIRMABLE)),
            )
        except (ValidationError, TypeError) as err:
            return self._escalate(
                state, EscalationReason.FIELD_INVALID, {"problem": type(err).__name__}
            )
        pending = PendingConfirmation(
            trip_id=state["trip_id"],
            fields=reservation.model_dump(
                mode="json", include=set(Reservation.CONFIRMABLE)
            ),
            source_text=result.source_text,
            unconfirmed=Reservation.CONFIRMABLE,
        )
        path = _Path(state["status"]).to(S.AWAITING_CONFIRMATION)
        return {
            "reader": result,
            "reservation": reservation,
            "pending": pending,
            **path.update(),
        }

    def await_confirmation(self, state: PlanningState) -> dict[str, Any]:
        """HUMAN APPROVAL. Pauses the graph until the user confirms every field."""
        reservation = state.get("reservation")  # None while fields are still missing
        if reservation is not None and reservation.is_fully_confirmed:
            return {}
        if reservation is None and state.get("pending") is None:
            return self._escalate(
                state, EscalationReason.FIELD_INVALID, {"problem": "nothing to confirm"}
            )
        rounds = state.get("confirm_rounds", 0) + 1
        if rounds > MAX_CONFIRM_ROUNDS:
            return self._escalate(
                state, EscalationReason.FIELD_INVALID, {"rounds": str(rounds)}
            )
        assert reservation is not None or state.get("pending") is not None
        pending = state.get("pending") or PendingConfirmation(
            trip_id=state["trip_id"],
            fields=reservation.model_dump(  # type: ignore[union-attr]
                mode="json", include=set(Reservation.CONFIRMABLE)
            ),
            unconfirmed=tuple(
                f
                for f in Reservation.CONFIRMABLE
                if f not in reservation.user_confirmed_fields  # type: ignore[union-attr]
            ),
        )
        answer = interrupt(pending.model_dump(mode="json"))  # <- the graph stops here
        if not isinstance(answer, dict):
            answer = {}
        if answer.get("cancel"):
            path = _Path(state["status"]).to(S.CANCELLED)
            return {"cancelled": True, "outcome": "cancelled", **path.update()}

        said = {
            f
            for f in answer.get("confirmed_fields", [])
            if f in Reservation.CONFIRMABLE
        }
        corrections = {
            k: v
            for k, v in dict(answer.get("corrections", {})).items()
            if k in Reservation.CONFIRMABLE
        }
        if reservation is not None:
            data = reservation.model_dump(mode="json")
            before = set(reservation.user_confirmed_fields)
        else:  # some fields are still missing: start from what the Reader found
            data = dict(pending.fields)
            before = {f for f in pending.fields if f not in pending.unconfirmed}
        data.update(corrections)
        confirmed = {f for f in before | said if f in data}
        confirmed -= (
            set(corrections) - said
        )  # a corrected field must be confirmed again
        found = {f: data[f] for f in Reservation.CONFIRMABLE if f in data}
        try:
            ConfirmedFields.model_validate(found)  # a bad value is asked about again
            missing = tuple(f for f in Reservation.CONFIRMABLE if f not in found)
            if missing:
                updated = None
            else:
                data["user_confirmed_fields"] = [
                    f for f in Reservation.CONFIRMABLE if f in confirmed
                ]
                if reservation is None:
                    data["trip_id"] = state["trip_id"]
                    data["provenance"] = Provenance(
                        source="confirmation reader and user", fetched_at=self.clock()
                    ).model_dump(mode="json")
                updated = Reservation.model_validate(data)
        except ValidationError:
            return {"confirm_rounds": rounds}  # an invalid correction: ask again
        new_pending = PendingConfirmation(
            trip_id=state["trip_id"],
            fields=found,
            source_text=pending.source_text,
            unconfirmed=tuple(f for f in Reservation.CONFIRMABLE if f not in confirmed),
            missing=missing,
        )
        if updated is None:
            return {"pending": new_pending, "confirm_rounds": rounds}
        new_pending = new_pending.model_copy(
            update={
                "fields": updated.model_dump(
                    mode="json", include=set(Reservation.CONFIRMABLE)
                )
            }
        )
        return {
            "reservation": updated,
            "pending": new_pending,
            "confirm_rounds": rounds,
        }

    def confirmed(self, state: PlanningState) -> dict[str, Any]:
        path = _Path(state["status"]).to(S.CONFIRMED)
        out = path.update()
        if state.get("announce", True):
            out["events"] = [
                self._event(state, "ReservationConfirmed", state["reservation"], "user")
            ]
        return out

    def conditions(self, state: PlanningState) -> dict[str, Any]:
        reservation = state["reservation"]
        park = PARK_OF[reservation.campground_id]
        now = self.clock()
        try:
            found = tuple(
                self.agents.conditions.get(park, day, now)
                for day in _days(reservation.arrival_date, reservation.departure_date)
            )
        except DataUnavailable as err:
            return self._escalate(
                state, EscalationReason.STALE_DATA, {"source": str(err)[:80]}
            )
        except Exception as err:  # noqa: BLE001 - any agent crash becomes an escalation
            _log_crash(state, err)
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {"agent": "conditions", "error": type(err).__name__},
            )
        path = _Path(state["status"]).to(S.PLANNING)
        return {"conditions": found, **path.update()}

    def planner(self, state: PlanningState) -> dict[str, Any]:
        revision = state.get("revision", 0) + 1
        request = PlannerRequest(
            trip_id=state["trip_id"],
            revision=revision,
            reservation=state["reservation"],
            profile=state["profile"],
            conditions=tuple(state["conditions"]),
            feedback=tuple(state.get("feedback", ())),
        )
        try:
            plan = self.agents.planner.plan(request)
        except Exception as err:  # noqa: BLE001 - any agent crash becomes an escalation
            if is_no_safe_hikes(err):  # an answer for the user, not a crash
                return self._escalate(state, EscalationReason.NO_SAFE_HIKES)
            _log_crash(state, err)
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {"agent": "trip_planner", "error": type(err).__name__},
            )
        if plan.trip_id != state["trip_id"] or plan.revision != revision:
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {
                    "agent": "trip_planner",
                    "problem": f"expected revision {revision}, got {plan.revision}",
                },
            )
        step = guard.Step("trip_planner", guard.plan_fingerprint(plan))
        out: dict[str, Any] = {
            "plan": plan,
            "revision": revision,
            "steps": [step],
            "events": [self._event(state, "PlanProposed", plan, "trip_planner")],
            "feedback": (),
        }
        verdict = guard.check([*state.get("steps", []), step])
        if verdict.tripped:
            out.update(
                self._escalate(
                    state, EscalationReason.LOOP_GUARD, {"guard": verdict.reason}
                )
            )
        return out

    def safety(self, state: PlanningState) -> dict[str, Any]:
        plan = state["plan"]
        path = _Path(state["status"]).to(S.SAFETY_CHECK)
        try:
            result = self.agents.safety.check(
                plan, state["conditions"], state["profile"], self.clock()
            )
        except Exception as err:  # noqa: BLE001 - any agent crash becomes an escalation
            _log_crash(state, err)
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {"agent": "safety_checker", "error": type(err).__name__},
                path=path,
            )
        if result.trip_id != plan.trip_id or result.plan_revision != plan.revision:
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {
                    "agent": "safety_checker",
                    "problem": "result is for a different plan or revision",
                },
                path=path,
            )
        failed = tuple(r.rule_id for r in result.rule_results if not r.passed)
        step = guard.Step("safety_checker", guard.fingerprint(result.status, failed))
        out: dict[str, Any] = {
            "safety": result,
            "steps": [step],
            "events": [self._event(state, "SafetyChecked", result, "safety_checker")],
        }
        if result.status == "pass":
            return {**out, **path.update()}

        fixable = [r for r in failed if r not in NON_FIXABLE_RULES]
        replans = state.get("safety_replans", 0)
        if not fixable:  # only stale data: nothing the Planner can change
            return {
                **out,
                **self._escalate(
                    state,
                    EscalationReason.STALE_DATA,
                    {"rules": ",".join(failed)},
                    path=path,
                ),
            }
        if replans >= guard.MAX_SAFETY_REPLANS:
            return {
                **out,
                **self._escalate(
                    state,
                    EscalationReason.SAFETY_UNRESOLVED,
                    {"rules": ",".join(fixable)},
                    result.explanation or "",
                    path=path,
                ),
            }
        verdict = guard.check([*state.get("steps", []), step])
        if verdict.tripped:
            return {
                **out,
                **self._escalate(
                    state,
                    EscalationReason.LOOP_GUARD,
                    {"guard": verdict.reason},
                    path=path,
                ),
            }
        feedback = (result.explanation or "",) if result.explanation else ()
        feedback += (f"Safety rules that failed: {', '.join(fixable)}.",)
        path.to(S.PLANNING)  # a flag sends the plan back to the Planner
        return {
            **out,
            **path.update(),
            "feedback": feedback,
            "safety_replans": replans + 1,
        }

    def reviewer(self, state: PlanningState) -> dict[str, Any]:
        plan = state["plan"]
        path = _Path(state["status"]).to(S.REVIEW)
        round_number = state.get("send_backs", 0) + 1
        try:
            result = self.agents.reviewer.review(
                plan, state["reservation"], state["safety"], round_number, self.clock()
            )
        except Exception as err:  # noqa: BLE001 - any agent crash becomes an escalation
            _log_crash(state, err)
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {"agent": "reviewer", "error": type(err).__name__},
                path=path,
            )
        if (
            result.trip_id != plan.trip_id
            or result.plan_revision != plan.revision
            or result.round_number != round_number
        ):
            return self._escalate(
                state,
                EscalationReason.AGENT_ERROR,
                {
                    "agent": "reviewer",
                    "problem": "verdict is for a different plan, revision or round",
                },
                path=path,
            )
        step = guard.Step("reviewer", guard.fingerprint(result.verdict, result.reason))
        out: dict[str, Any] = {
            "review": result,
            "steps": [step],
            "events": [self._event(state, "PlanReviewed", result, "reviewer")],
        }
        if result.verdict == "approved":
            return {**out, **path.update()}
        if result.verdict == "escalate" or round_number > guard.MAX_SEND_BACKS:
            reason = (
                result.reason or "The Reviewer found problems it could not resolve."
            )
            return {
                **out,
                **self._escalate(
                    state,
                    EscalationReason.REVIEW_EXHAUSTED,
                    {"unresolved": reason[:300], "rounds": str(round_number)},
                    f"Still unresolved: {reason}",
                    path=path,
                ),
            }
        verdict = guard.check([*state.get("steps", []), step])
        if verdict.tripped:
            return {
                **out,
                **self._escalate(
                    state,
                    EscalationReason.LOOP_GUARD,
                    {"guard": verdict.reason},
                    path=path,
                ),
            }
        path.to(S.PLANNING)  # sent back: the Planner revises
        return {
            **out,
            **path.update(),
            "feedback": (result.reason or "",),
            "send_backs": state.get("send_backs", 0) + 1,
        }

    def finalize(self, state: PlanningState) -> dict[str, Any]:
        path = _Path(state["status"]).to(S.PLAN_READY)
        return {**path.update(), "outcome": "ready"}

    # ---- edges -----------------------------------------------------------------------
    @staticmethod
    def _route_start(state: PlanningState) -> str:
        return {
            "email": "read_email",
            "confirmed": "await_confirmation",
            "replan": "conditions",
        }[state["entry"]]

    @staticmethod
    def _after_read(state: PlanningState) -> str:
        return END if state.get("escalation") else "await_confirmation"

    @staticmethod
    def _after_confirm(state: PlanningState) -> str:
        if state.get("cancelled") or state.get("escalation"):
            return END
        reservation = state.get("reservation")
        return (
            "confirmed"
            if reservation is not None and reservation.is_fully_confirmed
            else "await_confirmation"
        )

    @staticmethod
    def _after_conditions(state: PlanningState) -> str:
        return END if state.get("escalation") else "planner"

    @staticmethod
    def _after_planner(state: PlanningState) -> str:
        return END if state.get("escalation") else "safety"

    @staticmethod
    def _after_safety(state: PlanningState) -> str:
        if state.get("escalation"):
            return END
        return "planner" if state["status"] == S.PLANNING else "reviewer"

    @staticmethod
    def _after_review(state: PlanningState) -> str:
        if state.get("escalation"):
            return END
        return "planner" if state["status"] == S.PLANNING else "finalize"

    def _build(self):
        g = StateGraph(PlanningState)
        for name in (
            "read_email",
            "await_confirmation",
            "confirmed",
            "conditions",
            "planner",
            "safety",
            "reviewer",
            "finalize",
        ):
            g.add_node(name, getattr(self, name))
        g.add_conditional_edges(
            START, self._route_start, ["read_email", "await_confirmation", "conditions"]
        )
        g.add_conditional_edges(
            "read_email", self._after_read, ["await_confirmation", END]
        )
        g.add_conditional_edges(
            "await_confirmation",
            self._after_confirm,
            ["confirmed", "await_confirmation", END],
        )
        g.add_edge("confirmed", "conditions")
        g.add_conditional_edges("conditions", self._after_conditions, ["planner", END])
        g.add_conditional_edges("planner", self._after_planner, ["safety", END])
        g.add_conditional_edges(
            "safety", self._after_safety, ["planner", "reviewer", END]
        )
        g.add_conditional_edges(
            "reviewer", self._after_review, ["planner", "finalize", END]
        )
        g.add_edge("finalize", END)
        return g.compile(checkpointer=self.checkpointer)
