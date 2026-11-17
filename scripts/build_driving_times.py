"""Driving times between our campgrounds and trailheads, from OpenRouteService (driving-car).

Run from the project folder (needs ORS_API_KEY in .env):
    python scripts/build_driving_times.py

One matrix request per park covers every pair (2 campgrounds + 15 trailheads = 17 places, so
289 pairs per park). The answers go to data/clean/driving_times.csv, which the driving_time tool
reads offline. Re-run it with the weekly refresh.

Fallback: OpenRouteService's road graph leaves out Glacier Point Road (closed for winter when
the graph was built), so it finds no route to Sentinel Dome, Taft Point and Dewey Point. Only
for pairs ORS can't route, one OSRM table request per park fills the gap (same OpenStreetMap
roads, public demo server, used once per refresh). Each row's `source` says which one it came
from. Those trails are in `closed_months` for winter anyway, so the drive time is for the season
the road is open.
"""

from __future__ import annotations

import csv
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime

from common import ROOT, load_key

URL = "https://api.openrouteservice.org/v2/matrix/driving-car"
OSRM_URL = "https://router.project-osrm.org/table/v1/driving/"
ORS_SOURCE = "openrouteservice driving-car (matrix)"
OSRM_SOURCE = (
    "osrm driving (router.project-osrm.org table; fallback where ORS has no route)"
)
CLEAN = ROOT / "data" / "clean"
OUT = CLEAN / "driving_times.csv"
RAW = ROOT / "data" / "raw" / "ors" / "driving_matrix"
M_PER_MILE = 1609.344


def places(park_code: str) -> list[dict[str, str]]:
    """Campgrounds then trailheads in one park, each with kind, id, lat and lon."""
    out = []
    with (CLEAN / "campgrounds.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["park_code"] == park_code:
                out.append(
                    {
                        "kind": "campground",
                        "id": r["campground_id"],
                        "lat": r["latitude"],
                        "lon": r["longitude"],
                    }
                )
    with (CLEAN / "trails.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["park_code"] == park_code:
                out.append(
                    {
                        "kind": "trailhead",
                        "id": r["trail_id"],
                        "lat": r["trailhead_lat"],
                        "lon": r["trailhead_lon"],
                    }
                )
    return out


def matrix(points: list[dict[str, str]], key: str) -> dict:
    body = {
        "locations": [[float(p["lon"]), float(p["lat"])] for p in points],
        "metrics": ["duration", "distance"],
    }
    req = urllib.request.Request(
        URL,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Authorization": key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        raise SystemExit(f"ORS matrix error {e.code}: {detail}") from None


def osrm_table(points: list[dict[str, str]]) -> dict:
    coords = ";".join(f"{float(p['lon'])},{float(p['lat'])}" for p in points)
    req = urllib.request.Request(
        f"{OSRM_URL}{coords}?annotations=duration,distance",
        headers={"User-Agent": "trip-copilot-class-project"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    if data.get("code") != "Ok":
        raise SystemExit(
            f"OSRM table error: {data.get('code')} {data.get('message', '')}"
        )
    return data


def main() -> None:
    key = load_key("ORS_API_KEY")
    RAW.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    rows, missing = [], []
    for park in ("yose", "acad"):
        pts = places(park)
        data = matrix(pts, key)
        (RAW / f"{park}.json").write_text(
            json.dumps(
                {
                    "_meta": {"source": URL, "fetched_at": fetched_at, "places": pts},
                    "data": data,
                }
            ),
            encoding="utf-8",
        )
        needs_fallback = any(
            data["durations"][i][j] is None
            for i in range(len(pts))
            for j in range(len(pts))
            if i != j
        )
        osrm = None
        if needs_fallback:
            osrm = osrm_table(pts)
            (RAW / f"{park}_osrm.json").write_text(
                json.dumps(
                    {
                        "_meta": {
                            "source": OSRM_URL,
                            "fetched_at": fetched_at,
                            "places": pts,
                        },
                        "data": osrm,
                    }
                ),
                encoding="utf-8",
            )
        for i, a in enumerate(pts):
            for j, b in enumerate(pts):
                if b["kind"] != "trailhead" or i == j:
                    continue  # we only drive TO trailheads, never to the same place
                seconds, meters = data["durations"][i][j], data["distances"][i][j]
                source = ORS_SOURCE
                if (seconds is None or meters is None) and osrm is not None:
                    seconds, meters = osrm["durations"][i][j], osrm["distances"][i][j]
                    source = OSRM_SOURCE
                same = (a["lat"], a["lon"]) == (b["lat"], b["lon"])
                if seconds is None or meters is None:
                    missing.append(f"{a['id']} -> {b['id']}")
                    continue
                rows.append(
                    {
                        "park_code": park,
                        "from_kind": a["kind"],
                        "from_id": a["id"],
                        "to_trail_id": b["id"],
                        "minutes": 0 if same else max(1, round(seconds / 60)),
                        "miles": 0.0 if same else round(meters / M_PER_MILE, 1),
                        "source": source,
                        "fetched_at": fetched_at,
                    }
                )
        print(
            f"{park}: {len(pts)} places, {sum(r['park_code'] == park for r in rows)} pairs"
        )
    with OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    if missing:
        raise SystemExit(f"{len(missing)} pairs had no route: {missing[:5]}")
    print(f"Wrote {len(rows)} driving times to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
