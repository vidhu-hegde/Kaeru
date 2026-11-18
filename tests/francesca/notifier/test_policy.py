"""Quiet hours and which channels an alert uses (CLAUDE.md: quiet hours are for campsite alerts only)."""

from datetime import datetime, timedelta, timezone

import pytest

from notifier.policy import in_quiet_hours, plan_channels
from tests.francesca.notifier.notifier_helpers import PT, QUIET

UTC = timezone.utc  # noqa: UP017


def at(hour: int, minute: int = 0) -> datetime:
    """A UTC time that is `hour:minute` on 20 Nov 2026 in Los Angeles (UTC-8)."""
    return datetime(2026, 11, 20, 8, 0, tzinfo=UTC) + timedelta(
        hours=hour, minutes=minute
    )


@pytest.mark.parametrize(
    ("hour", "minute", "quiet"),
    [
        (22, 0, True),
        (23, 59, True),
        (0, 0, True),
        (6, 59, True),
        (7, 0, False),
        (12, 0, False),
        (21, 59, False),
    ],
)
def test_quiet_hours_wrap_midnight_in_the_users_time_zone(hour, minute, quiet) -> None:
    assert in_quiet_hours(at(hour, minute), QUIET) is quiet


def test_no_quiet_hours_means_never_quiet() -> None:
    assert in_quiet_hours(at(3), None) is False


def test_a_same_day_window_works_too() -> None:
    from schemas.watch import QuietHours

    nap = QuietHours(start="13:00", end="15:00", timezone=PT)  # type: ignore[arg-type]
    assert in_quiet_hours(at(14), nap) and not in_quiet_hours(at(15), nap)


def test_the_users_time_zone_is_used_not_utc() -> None:
    # 06:00 UTC is 22:00 the evening before in Los Angeles: quiet.
    assert in_quiet_hours(datetime(2026, 11, 21, 6, 0, tzinfo=UTC), QUIET)
    # 15:00 UTC is 07:00 in Los Angeles: quiet hours just ended. 14:59 UTC is still quiet.
    assert not in_quiet_hours(datetime(2026, 11, 20, 15, 0, tzinfo=UTC), QUIET)
    assert in_quiet_hours(datetime(2026, 11, 20, 14, 59, tzinfo=UTC), QUIET)


def test_a_campsite_alert_outside_quiet_hours_tries_sms_then_email() -> None:
    assert plan_channels("campsite_opening", False, True, True) == ["sms", "email"]


def test_a_campsite_alert_in_quiet_hours_uses_email_only() -> None:
    assert plan_channels("campsite_opening", True, True, True) == ["email"]


def test_a_campsite_alert_in_quiet_hours_without_email_is_held() -> None:
    assert plan_channels("campsite_opening", True, True, False) == []


@pytest.mark.parametrize(
    "kind", ["late_hiker", "checkin_reminder", "all_clear", "off_route_warning"]
)
def test_safety_alerts_ignore_quiet_hours_and_use_every_channel(kind) -> None:
    assert plan_channels(kind, True, True, True) == ["sms", "email"]
    assert plan_channels(kind, False, True, False) == ["sms"]
    assert plan_channels(kind, True, False, True) == ["email"]
