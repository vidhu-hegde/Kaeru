"""Turn the raw RIDB and NPS downloads into our own clean campground tables.

Run from the project folder (after fetch_ridb.py and fetch_nps.py):
    python scripts/build_campground_tables.py

Works offline: it only reads files already in data/raw and data/manual.

Writes to data/clean/:
    campgrounds.csv   - one row per campground (RIDB + NPS + hand-checked stay limits)
    campsites.csv     - one row per campsite (RIDB)
    sources.csv       - where every campground value came from, and when
    data_quality.md   - checks that compare the sources and flag problems
"""

import csv
import json
import math
from datetime import date, timedelta

from common import CAMPGROUNDS, ROOT

RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "clean"
STAY_LIMITS_FILE = ROOT / "data" / "manual" / "stay_limits.json"


# ---------- helpers ----------


def read_raw(path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["_meta"], payload["data"]


def attr(site: dict, name: str):
    """Value of a RIDB campsite attribute, or None when it is missing or empty."""
    for a in site.get("ATTRIBUTES") or []:
        if a["AttributeName"] == name:
            value = (a.get("AttributeValue") or "").strip()
            return value or None
    return None


def yes_no(value):
    if value is None:
        return None
    return {"yes": True, "no": False, "true": True, "false": False}.get(
        str(value).strip().lower()
    )


def to_int(value, zero_means_unknown=False):
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return None
    return None if (zero_means_unknown and n == 0) else n


def km_between(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def first_closure(operating_hours: list, as_of: date | None = None):
    """Return (start, end, name) of the NEXT full closure that has not ended on `as_of`.

    NPS can list several (e.g. a short "November Storm Closure" and the winter season). The
    earliest one still in force or still to come is the one that matters now; the weekly refresh
    moves on to the next one once it ends.
    """
    closures = []
    for block in operating_hours or []:
        for ex in block.get("exceptions") or []:
            hours = ex.get("exceptionHours") or {}
            if hours and all(v == "Closed" for v in hours.values()):
                end = ex.get("endDate")
                if as_of is None or not end or date.fromisoformat(end) >= as_of:
                    closures.append((ex.get("startDate") or "", end, ex.get("name")))
    if not closures:
        return None, None, None
    return min(closures, key=lambda c: c[0])


def write_csv(path, rows: list[dict]):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "" if v is None else v for k, v in row.items()})


# ---------- peak-season dates ----------

# Peak dates are computed for the NEXT peak season that has not ended on the day the data was
# downloaded (so the year moves forward by itself after each weekly refresh; promised on #29).
# peak_seasons.csv also lists the season after that, so trips planned across New Year are covered.


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th given weekday (Mon=0) of a month; n=-1 means the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = (
        date(year, month + 1, 1) - timedelta(days=1)
        if month < 12
        else date(year, 12, 31)
    )
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def rule_date(rule: str, year: int) -> date:
    """Turn a peak_rule value ('05-01', 'friday_before_memorial_day', 'columbus_day') into a date."""
    if rule == "friday_before_memorial_day":
        return nth_weekday(year, 5, 0, -1) - timedelta(
            days=3
        )  # Memorial Day = last Mon in May
    if rule == "columbus_day":
        return nth_weekday(year, 10, 0, 2)  # 2nd Monday in October
    month, day = (int(x) for x in rule.split("-"))
    return date(year, month, day)


def peak_year(peak_rule: dict, as_of: date) -> int:
    """The year of the next peak season that has not ended on `as_of`."""
    year = as_of.year
    if rule_date(peak_rule["end"], year) < as_of:
        year += 1
    return year


def downloaded_on(fetched_at: str) -> date:
    """'2026-11-10 23:08 UTC' -> date(2026, 11, 10)."""
    return date.fromisoformat(fetched_at[:10])


# ---------- build ----------


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    stay_limits = json.loads(STAY_LIMITS_FILE.read_text(encoding="utf-8"))

    # NPS records, matched to RIDB by the facility ID at the end of their booking link.
    nps_by_ridb_id, nps_meta = {}, {}
    for park_code in {c["park_code"] for c in CAMPGROUNDS.values()}:
        meta, records = read_raw(RAW / "nps" / f"campgrounds_{park_code}.json")
        nps_meta[park_code] = meta
        for rec in records:
            tail = (rec.get("reservationUrl") or "").rstrip("/").rsplit("/", 1)[-1]
            if tail.isdigit() and int(tail) in CAMPGROUNDS:
                nps_by_ridb_id[int(tail)] = rec

    campgrounds, campsites, sources, checks = [], [], [], []
    peak_years: dict[str, int] = {}

    for fid, cg in CAMPGROUNDS.items():
        ridb_meta, fac = read_raw(RAW / "ridb" / f"facility_{fid}.json")
        _, sites = read_raw(RAW / "ridb" / f"campsites_{fid}.json")
        nps = nps_by_ridb_id.get(fid)
        if nps is None:
            raise SystemExit(f"No NPS record found for {cg['name']} ({fid}).")
        stay = stay_limits[cg["park_code"]]
        nps_src = (
            "NPS API",
            nps_meta[cg["park_code"]]["source"],
            nps_meta[cg["park_code"]]["fetched_at"],
        )
        ridb_src = ("RIDB API", ridb_meta["source"], ridb_meta["fetched_at"])
        year = peak_year(stay["peak_rule"], downloaded_on(ridb_meta["fetched_at"]))
        peak_years[cg["park_code"]] = year
        manual_src = (
            stay["source_name"],
            stay["source_url"],
            f"checked by hand {stay['checked_on']}",
        )

        fees = nps.get("fees") or []
        site_fees = [
            float(f["cost"]) for f in fees if "group" not in f.get("title", "").lower()
        ]
        closed_from, closed_to, _closure_name = first_closure(
            nps.get("operatingHours"),
            downloaded_on(nps_meta[cg["park_code"]]["fetched_at"]),
        )
        amen = nps.get("amenities") or {}
        hours = (nps.get("operatingHours") or [{}])[0]

        row = {
            "campground_id": fid,
            "name": cg["name"],
            "park": cg["park"],
            "park_code": cg["park_code"],
            "nps_campground_id": nps.get("id"),
            "latitude": fac.get("FacilityLatitude"),
            "longitude": fac.get("FacilityLongitude"),
            "booking_url": nps.get("reservationUrl"),
            "nps_page_url": nps.get("url"),
            "phone": fac.get("FacilityPhone"),
            "reservable": fac.get("Reservable"),
            "fee_min_per_night_usd": min(site_fees)
            if site_fees
            else None,  # cheapest non-group site
            "fee_details": "; ".join(f"{f['title']}: ${f['cost']}" for f in fees),
            "season": (hours.get("description") or "").strip(),
            "closed_from": closed_from,
            "closed_to": closed_to,
            "stay_limit_peak_nights": stay["peak_nights"],
            "stay_limit_peak_period": stay["peak_period"],
            "stay_limit_peak_scope": stay["peak_scope"],
            "stay_limit_peak_scope_code": stay["peak_scope_code"],
            "stay_limit_peak_start": rule_date(
                stay["peak_rule"]["start"], year
            ).isoformat(),
            "stay_limit_peak_end": rule_date(
                stay["peak_rule"]["end"], year
            ).isoformat(),
            "stay_limit_year_nights": stay["year_nights"],
            "reservation_rules": (nps.get("reservationInfo") or "").strip(),
            "sites_total_nps": to_int((nps.get("campsites") or {}).get("totalSites")),
            "sites_total_ridb": len(sites),
            "sites_reservable_ridb": sum(
                1 for s in sites if s.get("CampsiteReservable")
            ),
            "potable_water": "; ".join(amen.get("potableWater") or []),
            "toilets": "; ".join(amen.get("toilets") or []),
            "showers": "; ".join(amen.get("showers") or []),
            "cell_reception": amen.get("cellPhoneReception"),
            "food_storage_lockers": amen.get("foodStorageLockers"),
        }
        campgrounds.append(row)

        field_source = {
            "campground_id": ridb_src,
            "latitude": ridb_src,
            "longitude": ridb_src,
            "phone": ridb_src,
            "reservable": ridb_src,
            "sites_total_ridb": ridb_src,
            "sites_reservable_ridb": ridb_src,
            "name": ("our project list (scripts/common.py)", "", ""),
            "park": ("our project list (scripts/common.py)", "", ""),
            "park_code": ("our project list (scripts/common.py)", "", ""),
            "stay_limit_peak_nights": manual_src,
            "stay_limit_peak_period": manual_src,
            "stay_limit_peak_scope": manual_src,
            "stay_limit_peak_scope_code": manual_src,
            "stay_limit_peak_start": manual_src,
            "stay_limit_peak_end": manual_src,
            "stay_limit_year_nights": manual_src,
        }
        for field in row:
            name, url, when = field_source.get(field, nps_src)
            sources.append(
                {
                    "table": "campgrounds",
                    "record_id": fid,
                    "field": field,
                    "source": name,
                    "source_url": url,
                    "fetched_at": when,
                }
            )

        for s in sites:
            campsites.append(
                {
                    "campsite_id": s.get("CampsiteID"),
                    "campground_id": fid,
                    "site_name": s.get("CampsiteName"),
                    "loop": s.get("Loop") or None,
                    "site_type": s.get("CampsiteType"),
                    "type_of_use": s.get("TypeOfUse"),
                    # RIDB stores 0,0 when a site was never placed on the map; keep those blank.
                    "latitude": s.get("CampsiteLatitude") or None,
                    "longitude": s.get("CampsiteLongitude") or None,
                    "reservable": s.get("CampsiteReservable"),
                    "accessible": s.get("CampsiteAccessible"),
                    "site_access": attr(s, "Site Access"),
                    "max_people": to_int(attr(s, "Max Num of People")),
                    "min_people": to_int(attr(s, "Min Num of People")),
                    "max_vehicles": to_int(attr(s, "Max Num of Vehicles")),
                    "max_vehicle_length_ft": to_int(
                        attr(s, "Max Vehicle Length"), zero_means_unknown=True
                    ),
                    "allowed_equipment": "; ".join(
                        sorted(
                            {
                                e.get("EquipmentName", "")
                                for e in s.get("PERMITTEDEQUIPMENT") or []
                            }
                            - {""}
                        )
                    ),
                    "pets_allowed": yes_no(attr(s, "Pets Allowed")),
                    "campfire_allowed": yes_no(attr(s, "Campfire Allowed")),
                    "shade": attr(s, "Shade"),
                    "checkin_time": attr(s, "Checkin Time"),
                    "checkout_time": attr(s, "Checkout Time"),
                    "source_url": ridb_meta["source"] + "/campsites",
                    "fetched_at": ridb_meta["fetched_at"],
                }
            )

        # --- quality checks for this campground ---
        nps_lat, nps_lon = float(nps["latitude"]), float(nps["longitude"])
        gap_km = km_between(
            fac["FacilityLatitude"], fac["FacilityLongitude"], nps_lat, nps_lon
        )
        far_sites = [
            s
            for s in sites
            if s.get("CampsiteLatitude")
            and s.get("CampsiteLongitude")
            and km_between(
                fac["FacilityLatitude"],
                fac["FacilityLongitude"],
                s["CampsiteLatitude"],
                s["CampsiteLongitude"],
            )
            > 3
        ]
        no_coords = [
            s
            for s in sites
            if not s.get("CampsiteLatitude") or not s.get("CampsiteLongitude")
        ]
        checks.append(
            {
                "name": cg["name"],
                "count_nps": row["sites_total_nps"],
                "count_ridb": row["sites_total_ridb"],
                "count_ridb_reservable": row["sites_reservable_ridb"],
                "location_gap_km": round(gap_km, 2),
                "far_sites": len(far_sites),
                "no_coords": len(no_coords),
                "booking_url_ok": str(fid) in (row["booking_url"] or ""),
                "closed_from": closed_from,
                "closed_to": closed_to,
            }
        )

    write_csv(OUT / "campgrounds.csv", campgrounds)
    # Sorted by ID so the weekly refresh diff shows real changes, not RIDB's answer order.
    campsites.sort(key=lambda s: (s["campground_id"], int(s["campsite_id"])))
    keep_unchanged_fetch_times(campsites, OUT / "campsites.csv")
    write_csv(OUT / "campsites.csv", campsites)
    write_csv(OUT / "sources.csv", sources)
    write_csv(OUT / "peak_seasons.csv", peak_season_rows(stay_limits, peak_years))
    (OUT / "data_quality.md").write_text(
        quality_report(checks, campsites, peak_years), encoding="utf-8"
    )
    # Every announced closure, not only the next one (#88).
    write_closures(
        OUT / "campground_closures.csv",
        closure_rows(
            nps_by_ridb_id, nps_meta, read_closures(OUT / "campground_closures.csv")
        ),
    )
    print(
        f"Wrote {len(campgrounds)} campgrounds, {len(campsites)} campsites, "
        f"{len(sources)} source rows to {OUT.relative_to(ROOT)}"
    )


def keep_unchanged_fetch_times(rows: list[dict], old_file) -> None:
    """Keep the old `fetched_at` on rows whose values did not change (Francesca, #75).

    Otherwise every weekly refresh rewrites all 841 campsite rows and the diff hides the few
    real changes. The kept time is still true: those values were fetched then and are the same.
    """
    if not old_file.exists():
        return
    with old_file.open(encoding="utf-8") as f:
        old = {r["campsite_id"]: r for r in csv.DictReader(f)}

    def text(row: dict) -> dict:
        return {
            k: "" if v is None else str(v) for k, v in row.items() if k != "fetched_at"
        }

    for row in rows:
        before = old.get(str(row["campsite_id"]))
        if before and text(before) == text(row):
            row["fetched_at"] = before["fetched_at"]


def peak_season_rows(stay_limits: dict, peak_years: dict[str, int]) -> list[dict]:
    """The next peak season per park and the one after it (for trips across New Year)."""
    rows = []
    for park_code in sorted(peak_years):
        stay = stay_limits[park_code]
        for year in (peak_years[park_code], peak_years[park_code] + 1):
            rows.append(
                {
                    "park_code": park_code,
                    "year": year,
                    "peak_start": rule_date(
                        stay["peak_rule"]["start"], year
                    ).isoformat(),
                    "peak_end": rule_date(stay["peak_rule"]["end"], year).isoformat(),
                    "peak_nights": stay["peak_nights"],
                    "peak_scope_code": stay["peak_scope_code"],
                    "source": f"{stay['source_name']} ({stay['source_url']}), rule "
                    f"{stay['peak_rule']['start']} to {stay['peak_rule']['end']}",
                    "checked_on": stay["checked_on"],
                }
            )
    return rows


def quality_report(
    checks: list[dict], campsites: list[dict], peak_years: dict[str, int]
) -> str:
    lines = [
        "# Campground data quality",
        "",
        "Generated by `scripts/build_campground_tables.py`. Re-run it after refreshing the raw data.",
        "",
        "## Checks per campground",
        "",
        (
            "| Campground | Sites (NPS) | Sites (RIDB) | Reservable (RIDB) | RIDB vs NPS location | "
            "Sites > 3 km from campground | Sites without coordinates | Booking link has RIDB ID | "
            "Closed (current listing) |"
        ),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in checks:
        closed = (
            f"{c['closed_from']} to {c['closed_to']}"
            if c["closed_from"]
            else "open all year"
        )
        lines.append(
            f"| {c['name']} | {c['count_nps']} | {c['count_ridb']} | {c['count_ridb_reservable']} | "
            f"{c['location_gap_km']} km | {c['far_sites']} | {c['no_coords']} | "
            f"{'yes' if c['booking_url_ok'] else '**NO**'} | {closed} |"
        )

    total = len(campsites)

    def share_missing(field):
        missing = sum(1 for s in campsites if s[field] in (None, ""))
        return f"{missing} of {total} ({round(100 * missing / total)}%)"

    lines += [
        "",
        "## Missing values in campsites.csv",
        "",
        "| Field | Missing |",
        "|---|---|",
    ]
    for field in [
        "latitude",
        "loop",
        "site_access",
        "max_people",
        "max_vehicles",
        "max_vehicle_length_ft",
        "pets_allowed",
        "campfire_allowed",
        "shade",
        "checkin_time",
        "allowed_equipment",
    ]:
        lines.append(f"| {field} | {share_missing(field)} |")

    lines += [
        "",
        "## Notes",
        "",
        "- **Site counts differ between NPS and RIDB.** NPS lists the sites the park advertises; RIDB lists every",
        "  site record, including ones that are not reservable. Use RIDB's `reservable` column when checking",
        "  availability, and NPS's count when describing the campground to users.",
        "- **Zeros mean unknown.** RIDB stores 0 for sizes nobody measured and 0,0 for sites never placed on",
        "  the map. `max_vehicle_length_ft`, `latitude` and `longitude` are left blank instead of 0.",
        "- **`fee_min_per_night_usd`** is the cheapest non-group site (e.g. Seawall walk-in sites are $22,",
        "  regular sites $30). The full list is in `fee_details`.",
        "- **Stay limits** are not in either API. They were copied by hand from the official pages listed in",
        "  `data/manual/stay_limits.json` and must be re-checked if the parks change their rules.",
        "- **Peak-season dates** (`stay_limit_peak_start` / `_end`) are computed for the next peak season",
        "  that had not ended on the download date ("
        + ", ".join(f"{p}: {y}" for p, y in sorted(peak_years.items()))
        + "), from the",
        "  rule in `stay_limits.json` (Acadia: Friday before Memorial Day to Columbus Day).",
        "  `peak_seasons.csv` also lists the season after that, for trips planned across New Year.",
        "  `stay_limit_peak_scope_code` says which stays count: `park` (all Acadia campgrounds) or",
        "  `valley_and_wawona` (all Yosemite Valley and Wawona campgrounds). The year limit counts the whole park.",
        "- **Seasonal closures** come from the NPS listing and change every year; refresh before relying on them.",
    ]
    return "\n".join(lines) + "\n"


CLOSURE_COLUMNS = [
    "campground_id",
    "name",
    "park_code",
    "closure_name",
    "starts_on",
    "ends_on",
    "days",
    "source_url",
    "fetched_at",
]


KEEP_ENDED_DAYS = 365  # an ended closure stays listed this long (#108)


def read_closures(path) -> list[dict]:
    """The closures file as it is now (before a rebuild), or [] if there is none."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def closure_rows(
    nps_by_ridb_id: dict, nps_meta: dict, previous: list[dict] | None = None
) -> list[dict]:
    """EVERY full closure NPS has announced for our campgrounds, including ones that ended in
    the last year.

    campgrounds.csv `closed_from` / `closed_to` hold only the next one. NPS can list several (a
    3-day storm closure, then the winter season), and a reader that sees only the storm would
    think the campground is open in winter (Sahana, #88). `days` counts both end dates.

    Ended closures stay for KEEP_ENDED_DAYS (#108): after a winter closure ends, NPS stops
    listing it, and until the next winter is announced Intake would have nothing to say "next
    winter is unknown" and would call December "open". So a closure that ended in the last
    year is kept, from NPS if it still lists it, otherwise carried over from `previous` (the
    file before this rebuild) with its original source and download time. A closure that had
    NOT ended but is no longer listed was withdrawn by the park, so it is dropped.
    """
    rows = []
    as_of_by_park = {
        p: downloaded_on(m["fetched_at"]) for p, m in nps_meta.items() if m
    }
    for fid, cg in CAMPGROUNDS.items():
        nps = nps_by_ridb_id.get(fid) or {}
        meta = nps_meta[cg["park_code"]]
        as_of = as_of_by_park[cg["park_code"]]
        for block in nps.get("operatingHours") or []:
            for ex in block.get("exceptions") or []:
                hours = ex.get("exceptionHours") or {}
                if not (hours and all(v == "Closed" for v in hours.values())):
                    continue
                start, end = ex.get("startDate"), ex.get("endDate")
                if not start or (
                    end
                    and date.fromisoformat(end)
                    < as_of - timedelta(days=KEEP_ENDED_DAYS)
                ):
                    continue
                rows.append(
                    {
                        "campground_id": fid,
                        "name": cg["name"],
                        "park_code": cg["park_code"],
                        "closure_name": (ex.get("name") or "").strip(),
                        "starts_on": start,
                        "ends_on": end or "",
                        "days": (
                            (date.fromisoformat(end) - date.fromisoformat(start)).days
                            + 1
                            if end
                            else ""
                        ),
                        "source_url": meta["source"],
                        "fetched_at": meta["fetched_at"],
                    }
                )
    listed = {(int(r["campground_id"]), r["starts_on"]) for r in rows}
    for old in previous or []:
        cid, start, end = int(old["campground_id"]), old["starts_on"], old["ends_on"]
        if (cid, start) in listed or not end:
            continue  # still listed by NPS, or open-ended (never "ended")
        as_of = as_of_by_park.get(old["park_code"])
        ended = date.fromisoformat(end)
        if as_of and as_of - timedelta(days=KEEP_ENDED_DAYS) <= ended < as_of:
            rows.append({**old, "campground_id": cid})  # ended, NPS stopped listing it
    return sorted(rows, key=lambda r: (int(r["campground_id"]), r["starts_on"]))


def write_closures(path, rows: list[dict]) -> None:
    """Like write_csv, but writes the header even when no closure is announced."""
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CLOSURE_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
