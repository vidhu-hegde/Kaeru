"""Build our curated trails table from the traced routes (OSM) and USGS elevations.

Run from the project folder (after fetch_trail_routes.py and fetch_usgs_elevation.py):
    python scripts/build_trails.py

Works offline. Writes to data/clean/:
    trails.csv          - one row per trail: distance, climb, difficulty, hazards, NPS comparison
    trails.geojson      - each trail's route line (for maps and the off-route check)
    trails_quality.md   - our numbers vs the numbers NPS publishes, with anything that needs a look
"""

import csv
import json
import math

from common import ROOT

TRAILS_FILE = ROOT / "data" / "manual" / "trails.json"
ROUTES_DIR = ROOT / "data" / "raw" / "ors" / "trails"
ELEV_DIR = ROOT / "data" / "raw" / "usgs"
OUT = ROOT / "data" / "clean"

M_PER_MILE = 1609.344
FT_PER_M = 3.28084
GAIN_NOISE_FT = 10.0  # ignore ups and downs smaller than this (elevation-model noise)

# Difficulty: the NPS Shenandoah rating, sqrt(2 x elevation gain in ft x distance in miles).
# Their 5 bands are folded into our 3: under 50 easy, 50-100 moderate, 100 and up hard.
EASY_BELOW, MODERATE_BELOW = 50, 100
DIFFICULTY_SOURCE = (
    "https://www.nps.gov/shen/planyourvisit/how-to-determine-hiking-difficulty.htm"
)

# When our number and the NPS number differ by more than BOTH limits, the trail is marked "review".
DIST_LIMIT_PCT, DIST_LIMIT_MI = 15, 0.3
GAIN_LIMIT_PCT, GAIN_LIMIT_FT = 25, 150

# NPS seasons as months (meteorological seasons).
SEASON_MONTHS = {
    "Winter": [12, 1, 2],
    "Spring": [3, 4, 5],
    "Summer": [6, 7, 8],
    "Fall": [9, 10, 11],
}

# Two trails overlap when at least OVERLAP_SHARE of one trail's 30 m sample points lie within
# OVERLAP_M of the other trail (so the Planner can avoid hiking the same path twice in a day).
OVERLAP_M, OVERLAP_SHARE = 30.0, 0.3

OSM_CREDIT = "Route data (c) OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)"
NO_HAZARDS = "none listed by NPS"


def months_text(months: list[int]) -> str:
    """Months as '1;2;12' (sorted), or '' for none."""
    return ";".join(str(m) for m in sorted(set(months)))


def season_ok_months(trail: dict) -> list[int]:
    """Months the trail is usually open AND (for Acadia) inside the NPS recommended seasons."""
    months = set(range(1, 13)) - set(trail.get("closed_months", []))
    if trail.get("nps_seasons"):
        recommended = {m for s in trail["nps_seasons"] for m in SEASON_MONTHS[s]}
        months &= recommended
    return sorted(months)


def near_share(
    points: list[tuple[float, float]], others: list[tuple[float, float]]
) -> float:
    """Share of `points` (lon, lat) lying within OVERLAP_M of any point in `others`."""
    if not points or not others:
        return 0.0
    lat0 = math.radians(points[0][1])
    kx, ky = (
        111_320 * math.cos(lat0),
        110_540,
    )  # metres per degree (fine at trail scale)
    limit2 = OVERLAP_M**2
    hits = 0
    for x, y in points:
        if any(
            ((x - ox) * kx) ** 2 + ((y - oy) * ky) ** 2 <= limit2 for ox, oy in others
        ):
            hits += 1
    return hits / len(points)


def find_overlaps(
    samples: dict[str, list[tuple[float, float]]], park_of: dict[str, str]
):
    """trail_id -> sorted list of trail_ids in the same park whose routes overlap it."""
    result: dict[str, list[str]] = {tid: [] for tid in samples}
    ids = sorted(samples)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if park_of[a] != park_of[b]:
                continue
            share = max(
                near_share(samples[a], samples[b]), near_share(samples[b], samples[a])
            )
            if share >= OVERLAP_SHARE:
                result[a].append(b)
                result[b].append(a)
    return {tid: sorted(v) for tid, v in result.items()}


def climb_and_descent(profile_ft: list[float]) -> tuple[float, float]:
    """Total up and down along an elevation profile, ignoring wiggles smaller than GAIN_NOISE_FT."""
    up = down = 0.0
    anchor = profile_ft[0]
    for e in profile_ft[1:]:
        if e - anchor >= GAIN_NOISE_FT:
            up += e - anchor
            anchor = e
        elif anchor - e >= GAIN_NOISE_FT:
            down += anchor - e
            anchor = e
    return up, down


LEVELS = ("easy", "moderate", "hard")


def nps_level(label: str | None) -> str | None:
    """Our level for an NPS label, taking the harder end of a range ("Easy to Moderate" -> moderate)."""
    if not label:
        return None
    text = label.lower()
    if "strenuous" in text:
        return "hard"
    if "moderate" in text:
        return "moderate"
    return "easy" if "easy" in text else None


def difficulty(
    distance_mi: float,
    gain_ft: float,
    technical: bool,
    nps_label: str | None = None,
) -> tuple[str, float, str]:
    """Rate a trail easy / moderate / hard. Cautious: never easier than the NPS's own label.

    The NPS formula underrates short, steep trails (the NPS page says so), so when NPS
    publishes a label we keep whichever of the two is harder.
    """
    score = math.sqrt(2 * gain_ft * distance_mi)
    if technical:
        return (
            "hard",
            score,
            "iron rungs and exposed cliffs (rated hard regardless of score)",
        )
    if score < EASY_BELOW:
        level, reason = "easy", f"score {score:.0f} is under {EASY_BELOW}"
    elif score < MODERATE_BELOW:
        level, reason = (
            "moderate",
            f"score {score:.0f} is {EASY_BELOW}-{MODERATE_BELOW}",
        )
    else:
        level, reason = "hard", f"score {score:.0f} is {MODERATE_BELOW} or more"
    from_nps = nps_level(nps_label)
    if from_nps and LEVELS.index(from_nps) > LEVELS.index(level):
        level, reason = from_nps, f"{reason}; raised to NPS rating '{nps_label}'"
    return level, score, reason


def compare(ours: float, nps, limit_pct: float, limit_abs: float):
    """Return (percent difference, needs_review). NPS value may be None."""
    if nps is None:
        return None, False
    if nps == 0:
        return None, abs(ours) > limit_abs
    pct = 100 * (ours - nps) / nps
    return round(pct), abs(pct) > limit_pct and abs(ours - nps) > limit_abs


def main() -> None:
    trails = json.loads(TRAILS_FILE.read_text(encoding="utf-8"))["trails"]
    rows, features = [], []
    samples = {
        t["trail_id"]: [
            (p["lon"], p["lat"])
            for p in json.loads(
                (ELEV_DIR / f"{t['trail_id']}.json").read_text(encoding="utf-8")
            )["data"]
        ]
        for t in trails
    }
    overlaps = find_overlaps(samples, {t["trail_id"]: t["park_code"] for t in trails})
    for t in trails:
        tid = t["trail_id"]
        route = json.loads((ROUTES_DIR / f"{tid}.json").read_text(encoding="utf-8"))
        elev = json.loads((ELEV_DIR / f"{tid}.json").read_text(encoding="utf-8"))
        if elev["_meta"]["route_fetched_at"] != route["_meta"]["fetched_at"]:
            raise SystemExit(
                f"{tid}: elevations are older than the route. Run fetch_usgs_elevation.py first."
            )
        feature = route["data"]["features"][0]
        one_way_m = feature["properties"]["summary"]["distance"]
        profile = [p["elevation_ft"] for p in elev["data"]]

        if t["route_type"] == "out_and_back":
            distance_mi = 2 * one_way_m / M_PER_MILE
            up, _ = climb_and_descent(profile + profile[::-1])
        else:
            distance_mi = one_way_m / M_PER_MILE
            up, _ = climb_and_descent(profile)

        ors_summary = feature["properties"]["summary"]
        ors_gain_ft = ors_summary.get("ascent", 0) * FT_PER_M
        if t["route_type"] == "out_and_back":
            ors_gain_ft += ors_summary.get("descent", 0) * FT_PER_M

        level, score, reason = difficulty(
            distance_mi, up, t.get("technical", False), t["nps_difficulty"]
        )
        dist_pct, dist_review = compare(
            distance_mi, t["nps_distance_mi"], DIST_LIMIT_PCT, DIST_LIMIT_MI
        )
        gain_pct, gain_review = compare(
            up, t["nps_gain_ft"], GAIN_LIMIT_PCT, GAIN_LIMIT_FT
        )
        trailhead = t["route"][0]

        rows.append(
            {
                "trail_id": tid,
                "name": t["name"],
                "park_code": t["park_code"],
                "route_type": t["route_type"],
                "trailhead_lat": trailhead[0],
                "trailhead_lon": trailhead[1],
                "distance_miles": round(distance_mi, 2),
                "elevation_gain_ft": round(up),
                "trailhead_elevation_ft": round(profile[0]),
                "max_elevation_ft": round(max(profile)),
                "difficulty": level,
                "difficulty_score": round(score),
                "difficulty_reason": reason,
                "technical": t.get("technical", False),
                "cliff_exposure": t.get("cliff_exposure", False),
                "storm_exposure": t.get("storm_exposure", False),
                # Bar Island: only crossable this many hours either side of low tide (D5).
                "needs_low_tide": t.get("tide_window_hours") is not None,
                "tide_window_hours": t.get("tide_window_hours"),
                "overlaps_with": ";".join(overlaps[tid]),
                "season_ok_months": months_text(season_ok_months(t)),
                "closed_months": months_text(t.get("closed_months", [])),
                "uncertain_months": months_text(t.get("uncertain_months", [])),
                "icy_months": months_text(t.get("icy_months", [])),
                "nps_seasons": ";".join(t.get("nps_seasons") or []),
                "access_extra_months": months_text(
                    (t.get("access_extra") or {}).get("months", [])
                ),
                "access_extra_miles": (t.get("access_extra") or {}).get("miles"),
                "access_extra_gain_ft": (t.get("access_extra") or {}).get("gain_ft"),
                "hazards": " | ".join(t["hazards"]) or NO_HAZARDS,
                "seasonal": t["seasonal"] or "",
                "season_sources": " ".join(t.get("season_sources", [])),
                "nps_distance_miles": t["nps_distance_mi"],
                "nps_elevation_gain_ft": t["nps_gain_ft"],
                "nps_difficulty": t["nps_difficulty"] or "",
                "distance_vs_nps_pct": dist_pct,
                "gain_vs_nps_pct": gain_pct,
                "check": "review" if (dist_review or gain_review) else "ok",
                "ors_gain_ft": round(ors_gain_ft),
                "nps_url": t["nps_url"],
                "source": (
                    "route: OpenStreetMap contributors (ODbL) via OpenRouteService foot-hiking; "
                    "elevation: USGS 3DEP (EPQS)"
                ),
                "fetched_at": elev["_meta"]["fetched_at"],
            }
        )
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "trail_id": tid,
                    "name": t["name"],
                    "park_code": t["park_code"],
                    "route_type": t["route_type"],
                    "source": "OpenStreetMap via OpenRouteService",
                    "fetched_at": route["_meta"]["fetched_at"],
                },
                # Drop ORS's own elevation (3rd number) and round: ~1 m precision is plenty.
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [round(p[0], 6), round(p[1], 6)]
                        for p in feature["geometry"]["coordinates"]
                    ],
                },
            }
        )

    with (OUT / "trails.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for r in rows:
            writer.writerow({k: "" if v is None else v for k, v in r.items()})
    (OUT / "trails.geojson").write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "attribution": OSM_CREDIT,
                "features": features,
            }
        ),
        encoding="utf-8",
    )
    (OUT / "trails_quality.md").write_text(quality_report(rows), encoding="utf-8")
    counts = {
        lvl: sum(r["difficulty"] == lvl for r in rows)
        for lvl in ("easy", "moderate", "hard")
    }
    print(
        f"Wrote {len(rows)} trails ({counts}); {sum(r['check'] == 'review' for r in rows)} marked review."
    )


def quality_report(rows: list[dict]) -> str:
    def pct(v):
        return "" if v is None or v == "" else f"{v:+d}%"

    lines = [
        "# Trail data quality",
        "",
        "Generated by `scripts/build_trails.py`. Our numbers are measured by code: distance from the",
        (
            "OpenStreetMap route, climb from USGS elevations every 30 m (ignoring wiggles under "
            f"{GAIN_NOISE_FT:.0f} ft). The NPS numbers are what the park publishes; "
            "they are only used to check ours."
        ),
        "",
        (
            f"A trail is marked **review** when distance differs from NPS by more than {DIST_LIMIT_PCT}% "
            f"and {DIST_LIMIT_MI} mi, or climb by more than {GAIN_LIMIT_PCT}% and {GAIN_LIMIT_FT} ft."
        ),
        (
            "**`ok` does not always mean a close match.** Both limits must be passed, so a large "
            "percentage on a small number stays `ok` (e.g. Lower Yosemite Fall +79% is only 39 ft "
            "of climb; Mirror Lake +92% is 92 ft). Read the percentages, not just the check."
        ),
        "",
        f"Difficulty uses the NPS Shenandoah rating ({DIFFICULTY_SOURCE}): sqrt(2 x climb ft x miles);",
        f"under {EASY_BELOW} easy, {EASY_BELOW}-{MODERATE_BELOW} moderate, {MODERATE_BELOW}+ hard.",
        (
            "To be cautious, a trail is never rated easier than the NPS's own label (the formula "
            "underrates short, steep trails), and trails with iron rungs are always hard."
        ),
        "",
        "| Trail | Miles (ours / NPS) | Climb ft (ours / NPS) | Difficulty (ours / NPS) | Check |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        nps_d = r["nps_distance_miles"] if r["nps_distance_miles"] is not None else "-"
        nps_g = (
            r["nps_elevation_gain_ft"]
            if r["nps_elevation_gain_ft"] is not None
            else "-"
        )
        lines.append(
            f"| {r['name']} | {r['distance_miles']} / {nps_d} {pct(r['distance_vs_nps_pct'])} | "
            f"{r['elevation_gain_ft']} / {nps_g} {pct(r['gain_vs_nps_pct'])} | "
            f"{r['difficulty']} / {r['nps_difficulty'] or '-'} | "
            f"{'**review**' if r['check'] == 'review' else 'ok'} |"
        )
    lines += [
        "",
        "## Seasons, exposure and overlaps",
        "",
        "Months are numbers (1 = January). `season_ok_months` = usually open and, for Acadia, inside",
        (
            "the NPS recommended seasons. Overlaps are found from the route shapes "
            f"(at least {OVERLAP_SHARE:.0%} of a route within {OVERLAP_M:.0f} m of the other)."
        ),
        "",
        "| Trail | OK months | Closed | Icy | Cliff | Storm | Overlaps with |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['name']} | {r['season_ok_months'] or '-'} | {r['closed_months'] or '-'} | "
            f"{r['icy_months'] or '-'} | {'yes' if r['cliff_exposure'] else ''} | "
            f"{'yes' if r['storm_exposure'] else ''} | {r['overlaps_with'] or '-'} |"
        )
    lines += [
        "",
        OSM_CREDIT + ". Elevation: USGS 3D Elevation Program (public domain).",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
