"""Builders and fake channels for the Notifier tests. No network, no real SMS or email."""

from __future__ import annotations

from datetime import date, datetime, timezone

from notifier.channels import ChannelError
from schemas import Contact, Opening, Provenance, Watch
from schemas.watch import QuietHours

UTC = timezone.utc  # noqa: UP017
T0 = datetime(2026, 11, 20, 18, 0, tzinfo=UTC)  # 10:00 in Los Angeles: not quiet
PROV = Provenance(source="test", fetched_at=T0)
PT = "America/Los_Angeles"
QUIET = QuietHours(start="22:00", end="07:00", timezone=PT)  # type: ignore[arg-type]


def make_opening(**overrides) -> Opening:
    base = {
        "opening_id": "w1|100|2026-11-20|2026-11-22",
        "watch_id": "w1",
        "campground_id": 232447,
        "campsite_id": "100",
        "site_name": "100",
        "loop": "Upper Pines",
        "start_date": date(2026, 11, 20),
        "end_date": date(2026, 11, 22),
        "nights": 2,
        "first_seen_at": T0,
        "provenance": PROV,
    }
    base.update(overrides)
    return Opening(**base)  # type: ignore[arg-type]


def make_watch(**overrides) -> Watch:
    base = {
        "watch_id": "w1",
        "nickname": "Thanksgiving trip",
        "campground_ids": (232447,),
        "start_date": date(2026, 11, 20),
        "end_date": date(2026, 11, 25),
        "min_nights": 2,
        "contact_ref": "c-self",
        "provenance": PROV,
    }
    base.update(overrides)
    return Watch(**base)  # type: ignore[arg-type]


def make_contact(
    ref: str = "c-self",
    phone: str | None = "+12075550101",
    email: str | None = "fran@example.com",
    role: str = "self",
) -> Contact:
    return Contact(
        contact_id=ref,
        user_id="u1",
        role=role,  # type: ignore[arg-type]
        name="Fran",
        phone=phone,
        email=email,
        provenance=PROV,
    )


class FakeChannel:
    """Records what it was asked to send. `fail` makes every send raise."""

    def __init__(self, name: str, fail: str | None = None) -> None:
        self.name = name
        self.fail = fail
        self.sent: list[tuple[str, str, str | None]] = []

    def send(self, to: str, text: str, subject: str | None = None) -> str:
        if self.fail:
            raise ChannelError(self.fail)
        self.sent.append((to, text, subject))
        return f"{self.name}-{len(self.sent)}"
