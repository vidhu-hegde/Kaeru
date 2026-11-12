"""Off-route check tests: distance to the trail, the 5-minute rule, GPX reading, the two
recorded hikes, and the link to the Check-in Monitor."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agents.checkin import CheckInMonitor, Contact, HikeDetails, Message
from agents.checkin.offroute import (
    EARTH_RADIUS_M,
    TRAILS_GEOJSON,
    GpsPoint,
    Route,
    load_route,
    read_gpx,
    replay_into,
    watch,
)

ROOT = Path(__file__).resolve().parents[2]
TRACKS = ROOT / "eval" / "gps_tracks"
EDT = timezone(timedelta(hours=-4))
LAT0, LON0 = 44.32, -68.25

# A straight 1 km trail running east from (LAT0, LON0).
EAST_KM = math.degrees(1000 / (EARTH_RADIUS_M * math.cos(math.radians(LAT0))))
ROUTE = Route("test-trail", [(LON0, LAT0), (LON0 + EAST_KM, LAT0)])


def north(metres: float) -> float:
    return LAT0 + math.degrees(metres / EARTH_RADIUS_M)


def t(minute: int) -> datetime:
    return datetime(2027, 7, 15, 9, 0, tzinfo=EDT) + timedelta(minutes=minute)


def points(*metres_north: float) -> list[GpsPoint]:
    """One point per minute, halfway along the trail, this many metres north of it."""
    return [
        GpsPoint(t(i), north(m), LON0 + EAST_KM / 2) for i, m in enumerate(metres_north)
    ]


# ---- Distance --------------------------------------------------------------------------
@pytest.mark.parametrize("metres", [0, 50, 100, 400])
def test_distance_to_the_trail(metres: float) -> None:
    assert ROUTE.distance_m(north(metres), LON0 + EAST_KM / 2) == pytest.approx(
        metres, abs=1
    )


def test_distance_past_the_end_of_the_trail() -> None:
    # 300 m east of the end: distance is to the end point, not to the infinite line.
    past = LON0 + EAST_KM * 1.3
    assert ROUTE.distance_m(LAT0, past) == pytest.approx(300, abs=2)


def test_route_needs_two_points() -> None:
    with pytest.raises(ValueError, match="2 points"):
        Route("x", [(LON0, LAT0)])


# ---- The 5-minute rule -----------------------------------------------------------------
def test_staying_on_the_trail_gives_no_events() -> None:
    assert watch(ROUTE, points(5, 20, 40, 90, 10)) == []


def test_one_bad_gps_reading_is_not_an_alarm() -> None:
    assert watch(ROUTE, points(5, 400, 5, 5)) == []


def test_away_for_four_minutes_is_not_an_alarm() -> None:
    assert watch(ROUTE, points(5, 200, 200, 200, 200, 5)) == []


def test_away_for_five_minutes_is_off_route_then_back() -> None:
    events = watch(ROUTE, points(5, 200, 200, 250, 300, 300, 300, 50))
    assert [e.kind for e in events] == ["off_route", "back_on_route"]
    off, back = events
    assert off.time == t(6) and off.away_since == t(1) and off.distance_m == 300
    assert back.time == t(7)


def test_two_separate_wrong_turns_give_two_alarms() -> None:
    away = [200] * 6
    events = watch(ROUTE, points(5, *away, 5, *away, 5))
    assert [e.kind for e in events] == ["off_route", "back_on_route"] * 2


def test_just_inside_100_m_counts_as_on_the_trail() -> None:
    # 99.5 m, not exactly 100: the flat-earth maths is a few millimetres off.
    assert watch(ROUTE, points(*([99.5] * 10))) == []


# ---- GPX files -------------------------------------------------------------------------
GPX = """<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>
<trkpt lat="44.1" lon="-68.1"><time>2027-07-15T13:01:00Z</time></trkpt>
<trkpt lat="44.0" lon="-68.0"><time>2027-07-15T13:00:00Z</time></trkpt>
</trkseg></trk></gpx>"""


def test_reads_gpx_in_time_order(tmp_path: Path) -> None:
    f = tmp_path / "t.gpx"
    f.write_text(GPX, encoding="utf-8")
    pts = read_gpx(f)
    assert [p.lat for p in pts] == [44.0, 44.1]
    assert pts[0].time.tzinfo is not None


def test_gpx_point_without_time_is_an_error(tmp_path: Path) -> None:
    f = tmp_path / "t.gpx"
    f.write_text(GPX.replace("<time>2027-07-15T13:01:00Z</time>", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="no time"):
        read_gpx(f)


def test_the_two_recorded_hikes_exist() -> None:
    on = read_gpx(TRACKS / "jordan_pond_on_route.gpx")
    off = read_gpx(TRACKS / "jordan_pond_off_route.gpx")
    assert len(on) > 100 and len(off) > len(on)


@pytest.mark.skipif(
    not TRAILS_GEOJSON.exists(), reason="trails.geojson not on this branch yet (PR #8)"
)
def test_recorded_hikes_on_the_real_trail() -> None:
    route = load_route("acad-jordan-pond-path")
    assert watch(route, read_gpx(TRACKS / "jordan_pond_on_route.gpx")) == []
    events = watch(route, read_gpx(TRACKS / "jordan_pond_off_route.gpx"))
    assert [e.kind for e in events] == ["off_route", "back_on_route"]
    assert events[0].distance_m > 200


def test_load_route_unknown_trail(tmp_path: Path) -> None:
    f = tmp_path / "trails.geojson"
    f.write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")
    with pytest.raises(KeyError, match="no route"):
        load_route("nope", f)


# ---- With the Check-in Monitor ---------------------------------------------------------
@dataclass
class FakeNotifier:
    sent: list[Message] = field(default_factory=list)

    def send(self, message: Message) -> None:
        self.sent.append(message)

    def of(self, kind: str) -> list[Message]:
        return [m for m in self.sent if m.kind == kind]


HOUR = t(60)


def started(back: datetime = HOUR) -> tuple[CheckInMonitor, FakeNotifier]:
    n = FakeNotifier()
    m = CheckInMonitor(n)
    m.start_hike(
        trip_id="trip-1",
        hike_ref="h1",
        hiker_ref="hiker-alex",
        expected_return_at=back,
        contacts=(Contact("contact-mom", "Mom"),),
        details=HikeDetails("Alex", "Test Trail", "Acadia", "Test trailhead", t(0)),
        now=t(0),
    )
    return m, n


def test_off_route_warns_the_hiker_not_the_contacts() -> None:
    m, n = started()
    replay_into(m, "h1", ROUTE, points(5, 200, 200, 250, 300, 300, 300, 50))
    (warning,) = n.of("off_route_warning")
    assert warning.recipient_ref == "hiker-alex"
    assert "300 m off Test Trail" in warning.body and "9:01 am" in warning.body
    assert n.of("late_hiker") == []


def test_same_wrong_turn_warns_once_a_new_one_warns_again() -> None:
    m, n = started()
    m.off_route("h1", t(1), 300, t(6))
    m.off_route("h1", t(1), 320, t(7))  # same episode
    m.off_route("h1", t(20), 250, t(25))  # a new wrong turn
    assert len(n.of("off_route_warning")) == 2


def test_no_warning_after_checking_in() -> None:
    m, n = started()
    m.check_in("h1", t(30))
    m.off_route("h1", t(31), 300, t(36))
    assert n.of("off_route_warning") == []


def test_late_alert_says_since_when_if_the_hiker_never_came_back() -> None:
    m, n = started(back=t(10))  # short hike: grace 60 min, alert at 10:10
    replay_into(m, "h1", ROUTE, points(5, 200, 200, 250, 300, 300, 300))
    m.tick(t(70))
    (alert,) = n.of("late_hiker")
    # 9:01 is when they left the trail, not 9:06 when the warning fired (review on #14).
    assert "seen them off the trail since 9:01 am" in alert.body


def test_late_alert_says_from_when_to_when_if_the_hiker_came_back() -> None:
    m, n = started(back=t(10))
    replay_into(m, "h1", ROUTE, points(5, 200, 200, 250, 300, 300, 300, 50))
    m.tick(t(70))
    (alert,) = n.of("late_hiker")
    assert "off the trail from 9:01 am to 9:07 am" in alert.body


def test_a_new_wrong_turn_starts_a_new_off_route_episode() -> None:
    m, _ = started()
    m.off_route("h1", t(1), 300, t(6))
    m.back_on_route("h1", t(7), t(7))
    m.off_route("h1", t(20), 250, t(25))
    record = m.store.get("h1")
    assert record is not None
    assert record.off_route_since == t(20) and record.off_route_until is None


def test_no_coordinates_are_kept_on_the_check_in() -> None:
    m, _ = started()
    replay_into(m, "h1", ROUTE, points(5, 200, 200, 250, 300, 300, 300, 50))
    record = m.store.get("h1")
    assert record is not None
    assert record.off_route_since == t(1) and record.off_route_until == t(7)
    text = repr(record)
    assert str(round(LAT0, 2)) not in text and str(round(LON0, 2)) not in text
