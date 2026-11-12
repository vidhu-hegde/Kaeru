"""Makes the two simulated GPS hikes in this folder from the Jordan Pond Path route line.

    python eval/gps_tracks/make_tracks.py data/clean/trails.geojson

- jordan_pond_on_route.gpx: walks the whole loop at 2 mph with normal phone-GPS wobble (up to
  about 15 m).
- jordan_pond_off_route.gpx: the same walk, but about 40% of the way round the hiker takes a
  wrong turn, walks about 350 m away from the trail, wanders for 8 minutes, then comes back
  and finishes the loop.

Fixed random seed, so the files come out the same every time.
"""

from __future__ import annotations

import itertools
import json
import math
import random
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

TRAIL_ID = "acad-jordan-pond-path"
START = datetime(2027, 7, 15, 9, 0, tzinfo=timezone(timedelta(hours=-4)))
STEP_S = 30
SPEED_MS = 0.894  # 2 mph
WOBBLE_M = 8  # GPS noise (standard deviation), capped at 15 m
EARTH_RADIUS_M = 6_371_000
HERE = Path(__file__).resolve().parent


def to_xy(lon: float, lat: float, lon0: float, lat0: float) -> tuple[float, float]:
    x = math.radians(lon - lon0) * math.cos(math.radians(lat0)) * EARTH_RADIUS_M
    return x, math.radians(lat - lat0) * EARTH_RADIUS_M


def to_lonlat(x: float, y: float, lon0: float, lat0: float) -> tuple[float, float]:
    lat = lat0 + math.degrees(y / EARTH_RADIUS_M)
    lon = lon0 + math.degrees(x / (EARTH_RADIUS_M * math.cos(math.radians(lat0))))
    return lon, lat


def walk_along(
    xy: list[tuple[float, float]], step_m: float
) -> list[tuple[float, float]]:
    """Points every step_m metres along the line."""
    out = [xy[0]]
    carry = 0.0
    for (ax, ay), (bx, by) in itertools.pairwise(xy):
        seg = math.hypot(bx - ax, by - ay)
        d = step_m - carry
        while d <= seg:
            out.append((ax + (bx - ax) * d / seg, ay + (by - ay) * d / seg))
            d += step_m
        carry = seg - (d - step_m)
    return out


def wobble(p: tuple[float, float], rng: random.Random) -> tuple[float, float]:
    dx = max(-15.0, min(15.0, rng.gauss(0, WOBBLE_M)))
    dy = max(-15.0, min(15.0, rng.gauss(0, WOBBLE_M)))
    return p[0] + dx, p[1] + dy


def detour(
    at: tuple[float, float],
    heading: tuple[float, float],
    line: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Walk ~350 m away at a right angle to the trail, wander 8 minutes, walk back.

    Of the two right angles, take the one that ends farther from the trail, so the hiker
    doesn't just cut across the loop to the other side.
    """
    hx, hy = heading
    norm = math.hypot(hx, hy) or 1.0
    reach = SPEED_MS * STEP_S * 13

    def gap(sign: float) -> float:
        ex, ey = at[0] - sign * hy / norm * reach, at[1] + sign * hx / norm * reach
        return min(math.hypot(ex - x, ey - y) for x, y in line)

    sign = 1.0 if gap(1.0) >= gap(-1.0) else -1.0
    px, py = -sign * hy / norm, sign * hx / norm  # perpendicular, away from the loop
    step = SPEED_MS * STEP_S
    out_steps = 13  # 13 x 27 m = ~350 m
    path = [
        (at[0] + px * step * i, at[1] + py * step * i) for i in range(1, out_steps + 1)
    ]
    far = path[-1]
    for i in range(16):  # 8 minutes of wandering in a small circle
        a = 2 * math.pi * i / 16
        path.append((far[0] + 60 * math.cos(a) - 60, far[1] + 60 * math.sin(a)))
    path += [
        (at[0] + px * step * i, at[1] + py * step * i) for i in range(out_steps, 0, -1)
    ]
    return path


def gpx(points: list[tuple[float, float]], name: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            '<gpx version="1.1" creator="TrailMate test data (simulated)" '
            'xmlns="http://www.topografix.com/GPX/1/1">'
        ),
        f"  <trk><name>{name}</name><trkseg>",
    ]
    for i, (lon, lat) in enumerate(points):
        t = (START + timedelta(seconds=STEP_S * i)).astimezone(UTC)
        lines.append(
            f'    <trkpt lat="{lat:.6f}" lon="{lon:.6f}"><time>{t:%Y-%m-%dT%H:%M:%SZ}</time></trkpt>'
        )
    lines += ["  </trkseg></trk>", "</gpx>", ""]
    return "\n".join(lines)


def main(geojson: Path) -> None:
    data = json.loads(geojson.read_text(encoding="utf-8"))
    (feature,) = [
        f for f in data["features"] if f["properties"]["trail_id"] == TRAIL_ID
    ]
    coords = feature["geometry"]["coordinates"]
    lon0, lat0 = coords[0][0], coords[0][1]
    line = [to_xy(c[0], c[1], lon0, lat0) for c in coords]
    path = walk_along(line, SPEED_MS * STEP_S)

    rng = random.Random(7)
    on = [wobble(p, rng) for p in path]

    turn = int(len(path) * 0.4)
    heading = (path[turn + 1][0] - path[turn][0], path[turn + 1][1] - path[turn][1])
    rng = random.Random(11)
    off = [wobble(p, rng) for p in path[:turn]]
    off += [wobble(p, rng) for p in detour(path[turn], heading, walk_along(line, 5))]
    off += [wobble(p, rng) for p in path[turn:]]

    for name, pts in (("jordan_pond_on_route", on), ("jordan_pond_off_route", off)):
        lonlat = [to_lonlat(x, y, lon0, lat0) for x, y in pts]
        (HERE / f"{name}.gpx").write_text(
            gpx(lonlat, name), encoding="utf-8", newline="\n"
        )
        print(
            f"wrote {name}.gpx: {len(lonlat)} points, {len(lonlat) * STEP_S / 60:.0f} min"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
