"""Look up USGS ground elevation every 30 m along each traced trail.

Run from the project folder (after fetch_trail_routes.py):
    python scripts/fetch_usgs_elevation.py            # only trails not done yet
    python scripts/fetch_usgs_elevation.py --all      # redo every trail

No API key needed. Uses the USGS Elevation Point Query Service (3DEP, about 10 m resolution in
the US). Writes data/raw/usgs/<trail_id>.json with one elevation per sample point.
"""

import itertools
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from common import ROOT

ROUTES_DIR = ROOT / "data" / "raw" / "ors" / "trails"
OUT_DIR = ROOT / "data" / "raw" / "usgs"
URL = "https://epqs.nationalmap.gov/v1/json"
SPACING_M = 30.0
WORKERS = 4  # parallel requests; kept small to be polite to the free service


def metres_between(a, b) -> float:
    """Distance between two [lon, lat] points."""
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, math.radians(b[0] - a[0])
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * 6371000 * math.asin(math.sqrt(h))


def resample(
    line: list[list[float]], spacing: float
) -> list[tuple[float, float, float]]:
    """Points every `spacing` metres along the line, as (distance_m, lon, lat). Always includes both ends."""
    out = [(0.0, line[0][0], line[0][1])]
    walked, next_at = 0.0, spacing
    for a, b in itertools.pairwise(line):
        seg = metres_between(a, b)
        while seg > 0 and walked + seg >= next_at:
            f = (next_at - walked) / seg
            out.append((next_at, a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
            next_at += spacing
        walked += seg
    if walked - out[-1][0] > 1:
        out.append((walked, line[-1][0], line[-1][1]))
    return out


def elevation_ft(lon: float, lat: float) -> float:
    params = urllib.parse.urlencode(
        {"x": lon, "y": lat, "wkid": 4326, "units": "Feet", "includeDate": "false"}
    )
    req = urllib.request.Request(
        f"{URL}?{params}", headers={"User-Agent": "trip-copilot-class-project"}
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                value = float(json.load(resp)["value"])
            if value < -1000:  # USGS returns -1000000 when it has no data
                raise ValueError("no elevation data at this point")
            return value
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def main() -> None:
    redo_all = "--all" in sys.argv
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for route_file in sorted(ROUTES_DIR.glob("*.json")):
        trail_id = route_file.stem
        out = OUT_DIR / f"{trail_id}.json"
        route_meta = json.loads(route_file.read_text(encoding="utf-8"))["_meta"]
        # Skip trails already done, unless the route was re-traced after these elevations were fetched.
        if (
            out.exists()
            and not redo_all
            and json.loads(out.read_text(encoding="utf-8"))["_meta"].get(
                "route_fetched_at"
            )
            == route_meta["fetched_at"]
        ):
            continue
        geometry = json.loads(route_file.read_text(encoding="utf-8"))["data"][
            "features"
        ][0]["geometry"]["coordinates"]
        samples = resample([[p[0], p[1]] for p in geometry], SPACING_M)
        with ThreadPoolExecutor(WORKERS) as pool:
            elevations = list(pool.map(lambda s: elevation_ft(s[1], s[2]), samples))
        rows = [
            {
                "distance_m": round(d, 1),
                "lon": round(lon, 6),
                "lat": round(lat, 6),
                "elevation_ft": round(e, 1),
            }
            for (d, lon, lat), e in zip(samples, elevations)
        ]
        meta = {
            "source": URL + " (USGS 3DEP)",
            "fetched_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "spacing_m": SPACING_M,
            "route_fetched_at": route_meta["fetched_at"],
        }
        out.write_text(json.dumps({"_meta": meta, "data": rows}), encoding="utf-8")
        print(
            f"  {trail_id:28} {len(rows):4} points, {min(elevations):6.0f}-{max(elevations):6.0f} ft"
        )
    print(f"Done. Files are in {OUT_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
