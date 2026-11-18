"""Quiet hours and the choice of channels. Pure functions: no clock, no network.

CLAUDE.md: quiet hours apply to campsite alerts ONLY, never to late-hiker safety alerts.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from schemas.alert import SAFETY_KINDS
from schemas.watch import QuietHours


def in_quiet_hours(now: datetime, quiet: QuietHours | None) -> bool:
    """True when `now` (in the user's time zone) is inside the window. Start counts, end does not."""
    if quiet is None:
        return False
    local = now.astimezone(ZoneInfo(quiet.timezone)).time()
    if quiet.start < quiet.end:
        return quiet.start <= local < quiet.end
    return local >= quiet.start or local < quiet.end  # wraps midnight


def plan_channels(
    kind: str, in_quiet: bool, has_phone: bool, has_email: bool
) -> list[str]:
    """The channels to try, in order. An empty list means: hold the alert (nothing may be sent).

    Safety kinds use every channel the person has, whatever the time. A campsite alert tries SMS
    then email, but in quiet hours only email (a text could wake them); with no email it is held.
    """
    if kind in SAFETY_KINDS:
        return (["sms"] if has_phone else []) + (["email"] if has_email else [])
    if in_quiet:
        return ["email"] if has_email else []
    return (["sms"] if has_phone else []) + (["email"] if has_email else [])
