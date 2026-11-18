"""The sent-alert log: why an alert is never sent twice, and what the alert history shows."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from notifier.sent_log import InMemorySentLog, SqliteSentLog

T = datetime(2026, 11, 20, 18, 0, tzinfo=timezone.utc)  # noqa: UP017


@pytest.fixture(params=["memory", "sqlite"])
def log(request, tmp_path):
    return (
        InMemorySentLog()
        if request.param == "memory"
        else SqliteSentLog(tmp_path / "s.db")
    )


def test_a_key_is_not_sent_until_a_send_succeeded(log) -> None:
    assert not log.was_sent("k", "sms")
    log.record(
        "k",
        "sms",
        "failed",
        T,
        error="boom",
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert not log.was_sent("k", "sms") and not log.any_sent("k")
    log.record(
        "k",
        "email",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert (
        log.was_sent("k", "email")
        and log.any_sent("k")
        and not log.was_sent("k", "sms")
    )


def test_history_is_newest_first_and_has_no_body_or_phone_number(log) -> None:
    log.record(
        "k1",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    later = T.replace(hour=19)
    log.record(
        "k2",
        "sms",
        "failed",
        later,
        error="21608",
        recipient_ref="c1",
        kind="late_hiker",
        alert_id="a2",
    )
    log.record(
        "k3",
        "sms",
        "sent",
        later,
        recipient_ref="someone-else",
        kind="late_hiker",
        alert_id="a3",
    )
    rows = log.history("c1")
    assert [r.alert_id for r in rows] == ["a2", "a1"]
    assert [r.status for r in rows] == ["failed", "sent"]
    assert set(vars(rows[0])) >= {"alert_id", "kind", "channel", "created_at", "status"}
    assert not any("+1" in str(v) for v in vars(rows[0]).values())


def test_the_stored_alert_comes_back_for_a_repeat(log) -> None:
    log.record(
        "k",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
        alert_json='{"x": 1}',
    )
    assert log.alert_json("k") == '{"x": 1}'
    assert log.alert_json("nope") is None


def test_forget_deletes_everything_about_a_person(log) -> None:
    log.record(
        "k",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert log.forget("c1") == 1
    assert log.history("c1") == [] and not log.any_sent("k")


def test_the_sqlite_log_survives_a_restart(tmp_path) -> None:
    path = tmp_path / "s.db"
    SqliteSentLog(path).record(
        "k",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert SqliteSentLog(path).was_sent("k", "sms")
