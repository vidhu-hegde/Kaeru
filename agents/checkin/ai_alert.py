"""The AI-worded late-hiker alert, through the shared LLM runner (llm/).

The timer has already decided to alert. The model only words the message, and its answer is
used only if it passes every code check (agents/safety/text_guard.py): every time and number
from the facts, the hiker's name, trail, trailhead and planned return time all present, "has not
contacted anyone else" said, no links, no claim that anyone was contacted, at most 480
characters. Otherwise the fixed template from messages.py goes out.

The alert is never skipped and never waits long for the model: the call gets at most
`deadline_s` seconds (default 5, since contacts are written one after another), then the
template is sent (CLAUDE.md: the late-hiker alert does not wait).

Prompt: prompts/late_hiker_alert_v1.md. The model sees the plan details below, never the
contact's phone number or any location.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from agents.safety.text_guard import check_text, choose, load_prompt
from llm.untrusted import untrusted

from . import messages

if TYPE_CHECKING:
    from .monitor import HikeDetails

AGENT = "checkin_messenger"  # llm/policy.py: Haiku, no tools
PROMPT = "late_hiker_alert_v1"
MAX_CHARS = 480  # about 3 SMS segments
NOT_CONTACTED = "not contacted anyone else"


class RunnerLike(Protocol):
    def run(self, agent: str, user: str, *, system: str, **kwargs: Any) -> Any: ...


def user_message(
    details: HikeDetails,
    contact_name: str,
    expected: datetime,
    off_route_since: datetime | None = None,
    off_route_until: datetime | None = None,
) -> str:
    tz = expected.tzinfo
    if off_route_since is None:
        off = "none"
    elif off_route_until is None:
        off = f"since {messages.clock(off_route_since.astimezone(tz))}"
    else:
        off = (
            f"from {messages.clock(off_route_since.astimezone(tz))} "
            f"to {messages.clock(off_route_until.astimezone(tz))}"
        )
    return (
        # Names are typed by users: wrapped as data so they can't act as instructions.
        f"Contact's first name: {untrusted('contact_name', contact_name, 100)}\n"
        f"Hiker's name: {untrusted('hiker_name', details.hiker_name, 100)}\n"
        f"Trail: {details.trail_name}, {details.park_name}\n"
        f"Started: {messages.clock(details.start_time)} from {details.trailhead}\n"
        f"Planned to be back by: {messages.clock(expected)} on {messages.day(expected)}\n"
        f"Last seen off the trail: {off}"
    )


class AIAlertWriter:
    """Same call as `messages.late_hiker`, so the Check-in Monitor can use either.

    `CheckInMonitor(notifier, store, alert_writer=AIAlertWriter(runner))`
    """

    def __init__(self, runner: RunnerLike | None, deadline_s: float = 5.0) -> None:
        self.runner = runner
        self.deadline_s = deadline_s

    def __call__(
        self,
        details: HikeDetails,
        contact_name: str,
        expected: datetime,
        off_route_since: datetime | None = None,
        off_route_until: datetime | None = None,
    ) -> str:
        template = messages.late_hiker(
            details, contact_name, expected, off_route_since, off_route_until
        )
        if self.runner is None:
            return template
        user = user_message(
            details, contact_name, expected, off_route_since, off_route_until
        )
        text = self._ask(user)
        if text is None:
            return template
        guard = check_text(
            text,
            f"{user}\n{template}",  # the template's own words (e.g. 911) are allowed too
            max_chars=MAX_CHARS,
            required=(
                details.hiker_name,
                details.trail_name,
                details.trailhead,
                messages.clock(expected),
                NOT_CONTACTED,
            ),
        )
        return choose(text, template, guard)

    def _ask(self, user: str) -> str | None:
        """The model's text, or None on any error, fallback or a slow answer."""
        runner = self.runner
        assert runner is not None
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(
                runner.run,
                AGENT,
                user,
                system=load_prompt(PROMPT),
                fallback=lambda: None,
            )
            result = future.result(timeout=self.deadline_s)
        except (FutureTimeout, Exception):  # noqa: BLE001 - the alert must go out regardless
            return None
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if result.used_fallback or not result.text:
            return None
        return str(result.text).strip()
