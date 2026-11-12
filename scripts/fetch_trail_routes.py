"""Trace each curated trail on OpenStreetMap using OpenRouteService's hiking router.

Run from the project folder:
    python scripts/fetch_trail_routes.py            # only trails not downloaded yet
    python scripts/fetch_trail_routes.py --all      # re-download every trail

Needs ORS_API_KEY in the .env file. Reads data/manual/trails.json and writes one file per trail
to data/raw/ors/trails/<trail_id>.json (the route line, distance, and ORS's own climb estimate).
"""

import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

from common import ROOT, load_key

TRAILS_FILE = ROOT / "data" / "manual" / "trails.json"
OUT_DIR = ROOT / "data" / "raw" / "ors" / "trails"
URL = "https://api.openrouteservice.org/v2/directions/foot-hiking/geojson"
SNAP_RADIUS_M = 400  # how far a route point may be from the nearest mapped path


def route(points: list[list[float]], key: str) -> dict:
    body = {
        # ORS wants [longitude, latitude]; our file stores [latitude, longitude].
        "coordinates": [[lon, lat] for lat, lon in points],
        "elevation": True,
        "radiuses": [SNAP_RADIUS_M] * len(points),
        "instructions": False,
    }
    req = urllib.request.Request(
        URL,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Authorization": key,
            "Content-Type": "application/json",
            "Accept": "application/geo+json",
        },
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if (
                e.code == 429 and attempt < 2
            ):  # rate limited (40 requests/minute on the free plan)
                time.sleep(20)
                continue
            detail = e.read().decode(errors="replace")[:300]
            raise RuntimeError(f"ORS error {e.code}: {detail}") from None
    raise RuntimeError("unreachable")


def main() -> None:
    key = load_key("ORS_API_KEY")
    redo_all = "--all" in sys.argv
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    trails = json.loads(TRAILS_FILE.read_text(encoding="utf-8"))["trails"]
    failed = []
    for t in trails:
        out = OUT_DIR / f"{t['trail_id']}.json"
        if out.exists() and not redo_all:
            continue
        try:
            data = route(t["route"], key)
        except RuntimeError as e:
            print(f"  FAILED {t['trail_id']}: {e}")
            failed.append(t["trail_id"])
            continue
        summary = data["features"][0]["properties"]["summary"]
        meta = {
            "source": URL,
            "fetched_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "route_points": t["route"],
        }
        out.write_text(json.dumps({"_meta": meta, "data": data}), encoding="utf-8")
        print(
            f"  {t['trail_id']:28} {summary.get('distance', 0) / 1609.344:5.2f} mi traced"
        )
        time.sleep(1.6)  # stay under the free plan's per-minute limit
    if failed:
        raise SystemExit(f"{len(failed)} trail(s) failed: {', '.join(failed)}")
    print(f"Done. Files are in {OUT_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
