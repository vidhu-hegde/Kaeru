"""Off-route check: replays a recorded GPS track against the planned trail and spots when the
hiker has left it.

Demo only (proposal): the app does not track location in the background. We replay recorded
tracks to show what a future phone app could do. GPS points are read from the file, checked
and thrown away; only the off-route events are kept (CLAUDE.md: store as little location
data as possible).

How it decides (team choices, see README):
  - A point is "away" when it is more than OFF_ROUTE_METERS from the trail line. Phone GPS is
    often 10-30 m off, so a small gap is normal.
  - The hiker is OFF ROUTE only after being away for OFF_ROUTE_MINUTES in a row. One bad GPS
    reading never raises an alarm.
  - They are BACK ON ROUTE at the first point near the trail again.

Run a replay from the repo root:
    python -m agents.checkin.offroute acad-jordan-pond-path eval/gps_tracks/jordan_pond_off_route.gpx
"""

from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol

ROOT = Path(__file__).resolve().parents[2]
TRAILS_GEOJSON = ROOT / "data" / "clean" / "trails.geojson"

OFF_ROUTE_METERS = 100
OFF_ROUTE_MINUTES = 5
EARTH_RADIUS_M = 6_371_000

LonLat = tuple[float, float]


@dataclass(frozen=True)
class GpsPoint:
    time: datetime
    lat: float
    lon: float


@dataclass(frozen=True)
class RouteEvent:
    kind: Literal["off_route", "back_on_route"]
    time: datetime
    distance_m: float  # how far from the trail at that moment
    away_since: datetime  # when the hiker first left the trail in this episode


class Route:
    """A trail line in flat metres around its first point (accurate enough for a few km)."""

    def __init__(self, trail_id: str, coords: Sequence[LonLat]) -> None:
        if len(coords) < 2:
            raise ValueError(f"route for {trail_id} needs at least 2 points")
        self.trail_id = trail_id
        self._lon0, self._lat0 = coords[0]
        self._points = [self._xy(lon, lat) for lon, lat in coords]

    def _xy(self, lon: float, lat: float) -> tuple[float, float]:
        x = math.radians(lon - self._lon0) * math.cos(math.radians(self._lat0))
        y = math.radians(lat - self._lat0)
        return x * EARTH_RADIUS_M, y * EARTH_RADIUS_M

    def distance_m(self, lat: float, lon: float) -> float:
        """Shortest distance from a point to the trail line, in metres."""
        px, py = self._xy(lon, lat)
        best = math.inf
        for (ax, ay), (bx, by) in zip(self._points, self._points[1:], strict=False):
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            t = 0.0 if length2 == 0 else ((px - ax) * dx + (py - ay) * dy) / length2
            t = min(1.0, max(0.0, t))
            best = min(best, math.hypot(px - (ax + t * dx), py - (ay + t * dy)))
        return best


def load_route(trail_id: str, path: Path = TRAILS_GEOJSON) -> Route:
    """The trail line from Hussain's trails.geojson."""
    data = json.loads(path.read_text(encoding="utf-8"))
    for feature in data["features"]:
        if feature["properties"]["trail_id"] == trail_id:
            coords = [
                (float(lon), float(lat))
                for lon, lat, *_ in feature["geometry"]["coordinates"]
            ]
            return Route(trail_id, coords)
    raise KeyError(f"no route for {trail_id} in {path}")


GPX_NS = {"gpx": "http://www.topografix.com/GPX/1/1"}


def read_gpx(path: Path) -> list[GpsPoint]:
    """Track points from a GPX file (the format most GPS apps export), in time order."""
    root = ET.parse(path).getroot()
    points = []
    for pt in root.iterfind(".//gpx:trkpt", GPX_NS):
        time_el = pt.find("gpx:time", GPX_NS)
        if time_el is None or not time_el.text:
            raise ValueError(f"{path}: a track point has no time")
        when = datetime.fromisoformat(time_el.text)
        points.append(GpsPoint(when, float(pt.attrib["lat"]), float(pt.attrib["lon"])))
    return sorted(points, key=lambda p: p.time)


class RouteWatcher:
    """Feeds GPS points one at a time, the way a live phone app would send them."""

    def __init__(
        self,
        route: Route,
        off_meters: float = OFF_ROUTE_METERS,
        off_minutes: float = OFF_ROUTE_MINUTES,
    ) -> None:
        self.route = route
        self.off_meters = off_meters
        self.off_after = timedelta(minutes=off_minutes)
        self._away_since: datetime | None = None
        self._off = False

    def feed(self, p: GpsPoint) -> RouteEvent | None:
        d = self.route.distance_m(p.lat, p.lon)
        if d > self.off_meters:
            self._away_since = self._away_since or p.time
            if not self._off and p.time - self._away_since >= self.off_after:
                self._off = True
                return RouteEvent("off_route", p.time, round(d), self._away_since)
            return None
        event = None
        if self._off and self._away_since:
            event = RouteEvent("back_on_route", p.time, round(d), self._away_since)
        self._off, self._away_since = False, None
        return event


def watch(
    route: Route,
    points: Iterable[GpsPoint],
    off_meters: float = OFF_ROUTE_METERS,
    off_minutes: float = OFF_ROUTE_MINUTES,
) -> list[RouteEvent]:
    """Replay points in order; return each time the hiker went off route or came back."""
    watcher = RouteWatcher(route, off_meters, off_minutes)
    return [e for p in points if (e := watcher.feed(p))]


class MonitorLike(Protocol):
    def tick(self, now: datetime) -> object: ...
    def off_route(
        self, hike_ref: str, away_since: datetime, distance_m: float, now: datetime
    ) -> object: ...
    def back_on_route(
        self, hike_ref: str, back_at: datetime, now: datetime
    ) -> object: ...


def replay_into(
    monitor: MonitorLike, hike_ref: str, route: Route, points: Iterable[GpsPoint]
) -> list[RouteEvent]:
    """Demo: play a recorded hike into the Check-in Monitor, running its timer as we go."""
    watcher = RouteWatcher(route)
    events = []
    for p in points:
        event = watcher.feed(p)
        if event is not None:
            events.append(event)
            if event.kind == "off_route":
                monitor.off_route(hike_ref, event.away_since, event.distance_m, p.time)
            else:
                monitor.back_on_route(hike_ref, event.time, p.time)
        monitor.tick(p.time)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay a GPS track against a trail.")
    parser.add_argument("trail_id")
    parser.add_argument("gpx", type=Path)
    parser.add_argument("--routes", type=Path, default=TRAILS_GEOJSON)
    args = parser.parse_args()
    route = load_route(args.trail_id, args.routes)
    points = read_gpx(args.gpx)
    events = watch(route, points)
    print(f"{len(points)} GPS points on {args.trail_id}")
    if not events:
        print("Stayed on the trail the whole time.")
    for e in events:
        if e.kind == "off_route":
            print(
                f"{e.time:%H:%M} UTC  OFF ROUTE: {e.distance_m:.0f} m from the trail since {e.away_since:%H:%M} UTC"
            )
        else:
            print(f"{e.time:%H:%M} UTC  back on the trail")


if __name__ == "__main__":
    main()
