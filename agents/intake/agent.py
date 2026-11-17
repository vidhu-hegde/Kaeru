"""The Intake agent: one question at a time, plain words, code checks every answer.

Matches the Orchestrator's port (`IntakeAgent.handle(trip_id, message) -> IntakeResult`, #23).
The app can also send structured answers (`answer(trip_id, question_id, value)`), e.g. a date
from the date picker or the Q9 checkbox.

Messages:
  - an answer to the question on screen: a choice's value, its label or its number, or text;
  - "change <question id>": ask that question again (the review screen's Change buttons);
  - "save" on the review screen: the user confirms everything.

No LLM in v1: the questions are fixed plain-language text from QUESTIONS.md, and every check is
code anyway (CLAUDE.md). An LLM could later reword replies through the shared runner without
changing anything here.

Saving: answers live in a `SessionStore`. `InMemoryStore` is used now; the memory task (Nov 17)
adds a store that survives a restart. The state is plain JSON, so any store works.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from .models import IntakeResult
from .questions import BY_ID
from .session import REVIEW, IntakeSession, SessionState, Step

WELCOME = "Hi! Let's plan your trip. I'll ask one question at a time."
# Honest about where openings come from (ADR 006, #38): for the class demo the Monitor
# replays saved Recreation.gov answers plus test cancellations, and never polls the live site.
DONE_WATCH = (
    "All saved. Your campsite watch is set. For this class demo, TrailMate checks saved "
    "campsite data and test cancellations, not the live Recreation.gov site. When it finds an "
    "opening, we'll text and email you."
)
# Unfinished conversations nobody has touched for this long are deleted (Supriya, #46): someone
# who stops halfway never reaches a trip end or an account deletion, so `forget` never runs.
STALE_AFTER = timedelta(days=30)

DONE_BOOKED = (
    "All saved. Next, paste or forward your booking email and we'll read the details."
)


class SessionStore(Protocol):
    """Where Intake keeps each trip's conversation (the answers so far). Plain JSON."""

    def get(self, trip_id: str) -> dict[str, Any] | None: ...

    def put(self, trip_id: str, state: dict[str, Any]) -> None: ...

    def delete(self, trip_id: str) -> bool:
        """Remove the trip's conversation. True if there was one."""
        ...

    def delete_unfinished_before(self, cutoff: datetime) -> int:
        """Remove conversations the user never confirmed ("Looks good, save it") and that
        weren't saved since `cutoff`. Returns how many were removed."""
        ...


class InMemoryStore:
    """Keeps sessions in memory. Copies through JSON, so only plain data is ever stored."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._data: dict[str, tuple[str, datetime]] = {}  # trip_id -> (JSON, saved at)
        self._clock = clock or (lambda: datetime.now(UTC))

    def get(self, trip_id: str) -> dict[str, Any] | None:
        found = self._data.get(trip_id)
        return json.loads(found[0]) if found is not None else None

    def put(self, trip_id: str, state: dict[str, Any]) -> None:
        self._data[trip_id] = (json.dumps(state), self._clock())

    def delete(self, trip_id: str) -> bool:
        return self._data.pop(trip_id, None) is not None

    def delete_unfinished_before(self, cutoff: datetime) -> int:
        stale = [
            trip_id
            for trip_id, (raw, saved_at) in self._data.items()
            if saved_at < cutoff and not json.loads(raw).get("confirmed")
        ]
        for trip_id in stale:
            del self._data[trip_id]
        return len(stale)


class IntakeAgent:
    def __init__(
        self,
        store: SessionStore | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.clock = clock or (lambda: datetime.now(UTC))
        self.store = store or InMemoryStore(clock=self.clock)

    # ---- the port ----------------------------------------------------------------------
    def handle(
        self, trip_id: str, message: str, user_id: str | None = None
    ) -> IntakeResult:
        """One chat message from the user. The first message of a trip only starts Intake."""
        session = self._load(trip_id, user_id)
        if not session.state.started:
            session.state.started = True
            return self._save(session, f"{WELCOME}\n\n{session.question().text}")
        text = str(message).strip()
        if text.lower().startswith("change ") and session.current() != REVIEW:
            step = session.change(text[len("change ") :].strip())
        else:
            step = session.answer(session.current(), text)
        return self._save(session, self._reply(session, step))

    def answer(
        self, trip_id: str, question_id: str, value: Any, user_id: str | None = None
    ) -> IntakeResult:
        """A structured answer from the app (date picker, checkbox, multi-select)."""
        session = self._load(trip_id, user_id)
        session.state.started = True
        step = session.answer(question_id, copy.deepcopy(value))
        return self._save(session, self._reply(session, step))

    def change(
        self, trip_id: str, question_id: str, user_id: str | None = None
    ) -> IntakeResult:
        session = self._load(trip_id, user_id)
        step = session.change(question_id)
        return self._save(session, self._reply(session, step))

    def forget(self, trip_id: str) -> bool:
        """Delete everything Intake saved for this trip: every answer, including names, phone
        numbers and emails. Called when the user deletes their account or the trip is over
        (CLAUDE.md: store as little as possible and delete it after the trip).

        Safe to call twice. Returns True if there was something to delete.
        """
        return self.store.delete(trip_id)

    def forget_unfinished(self, older_than: timedelta = STALE_AFTER) -> int:
        """Delete every conversation the user started but never finished, and hasn't touched
        for `older_than` (30 days by default). Their names, phone numbers and emails would
        otherwise stay forever. Finished ones are kept: `forget` removes those when the trip
        ends or the account is deleted. Meant to run once a day from the scheduler.

        Returns how many conversations were deleted.
        """
        return self.store.delete_unfinished_before(self.clock() - older_than)

    # ---- helpers -----------------------------------------------------------------------
    def _load(self, trip_id: str, user_id: str | None) -> IntakeSession:
        data = self.store.get(trip_id)
        if data is None:
            # Open question for #23: the port has no user ID yet, so one is made from the trip.
            state = SessionState(trip_id=trip_id, user_id=user_id or f"u-{trip_id}")
        else:
            state = SessionState.from_dict(data)
        return IntakeSession(state, self.clock())

    def _save(self, session: IntakeSession, reply: str) -> IntakeResult:
        self.store.put(session.state.trip_id, session.state.to_dict())
        return session.result(reply)

    def _reply(self, session: IntakeSession, step: Step) -> str:
        if step.error:
            return f"{step.error}\n\n{session.question().text}"
        if session.is_complete():
            booked = session.state.answers.get("has_booking") == "yes"
            return DONE_BOOKED if booked else DONE_WATCH
        parts: list[str] = []
        if step.warning:
            parts.append(step.warning)
        if step.cleared:
            asked = ", ".join(
                BY_ID[q].question_text(session.ctx).rstrip("?") for q in step.cleared
            )
            parts.append(f"Because of that change, I need to ask again: {asked}.")
        parts.append(session.question().text)
        return "\n\n".join(parts)
