"""Download campground and campsite data from RIDB (Recreation.gov) for our 4 campgrounds.

Run from the project folder:
    python scripts/fetch_ridb.py

Needs RIDB_API_KEY in the .env file. Uses only the Python standard library.

Writes:
    data/raw/ridb/facility_<id>.json   - full campground record
    data/raw/ridb/campsites_<id>.json  - every campsite in that campground
    data/raw/ridb/field_report.md      - which fields are filled and which are missing
"""

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "raw" / "ridb"
BASE_URL = "https://ridb.recreation.gov/api/v1"
PAGE_SIZE = 50  # RIDB's maximum page size

# RIDB facility IDs, confirmed by listing campgrounds under each park's RecArea
# (Yosemite = 2991, Acadia = 2554).
CAMPGROUNDS = {
    232447: ("Yosemite", "Upper Pines"),
    232449: ("Yosemite", "North Pines"),
    232508: ("Acadia", "Blackwoods"),
    234674: ("Acadia", "Seawall"),
}

# Facility fields that matter to our app (the rest are kept in the raw file).
FACILITY_FIELDS = [
    "FacilityName", "FacilityDescription", "FacilityDirections", "FacilityLatitude",
    "FacilityLongitude", "FacilityPhone", "FacilityEmail", "FacilityReservationURL",
    "FacilityUseFeeDescription", "FacilityAdaAccess", "StayLimit", "Reservable",
    "FACILITYADDRESS", "ACTIVITY", "MEDIA", "LINK",
]
CAMPSITE_FIELDS = [
    "CampsiteName", "CampsiteType", "TypeOfUse", "Loop", "CampsiteLatitude",
    "CampsiteLongitude", "CampsiteReservable", "CampsiteAccessible", "ATTRIBUTES",
    "PERMITTEDEQUIPMENT", "ENTITYMEDIA",
]


def load_api_key() -> str:
    key = os.environ.get("RIDB_API_KEY", "")
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("RIDB_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("RIDB_API_KEY is missing. Add it to the .env file.")
    return key


def get(path: str, key: str, **params) -> dict:
    url = f"{BASE_URL}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"apikey": key, "accept": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:  # rate limited: wait and retry
                time.sleep(5 * (attempt + 1))
                continue
            raise
    raise RuntimeError("unreachable")


def fetch_campsites(facility_id: int, key: str) -> list[dict]:
    sites, offset = [], 0
    while True:
        page = get(f"/facilities/{facility_id}/campsites", key, limit=PAGE_SIZE, offset=offset)
        sites.extend(page["RECDATA"])
        total = page["METADATA"]["RESULTS"]["TOTAL_COUNT"]
        offset += PAGE_SIZE
        if offset >= total or not page["RECDATA"]:
            return sites
        time.sleep(0.3)  # be polite to the API


def is_filled(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return True  # numbers and booleans count as filled


def pct(n: int, total: int) -> str:
    return f"{round(100 * n / total)}%" if total else "-"


def build_report(results: dict, fetched_at: str) -> str:
    lines = [
        "# RIDB field report",
        "",
        f"Source: RIDB API ({BASE_URL}), downloaded {fetched_at}.",
        "",
        "A field counts as filled when it is not empty. For campsite attributes,",
        '"zero" means the value is 0, which in RIDB usually means "not measured" rather than a real 0.',
        "",
        "## Campgrounds",
        "",
        "| Field | " + " | ".join(name for _, name in CAMPGROUNDS.values()) + " |",
        "|---|" + "---|" * len(CAMPGROUNDS),
    ]
    for field in FACILITY_FIELDS:
        row = ["yes" if is_filled(results[fid]["facility"].get(field)) else "**missing**" for fid in CAMPGROUNDS]
        lines.append(f"| {field} | " + " | ".join(row) + " |")

    lines += [
        "",
        "## Campsites",
        "",
        "| | " + " | ".join(name for _, name in CAMPGROUNDS.values()) + " |",
        "|---|" + "---|" * len(CAMPGROUNDS),
        "| Number of campsites | " + " | ".join(str(len(results[fid]["campsites"])) for fid in CAMPGROUNDS) + " |",
    ]
    for field in CAMPSITE_FIELDS:
        row = []
        for fid in CAMPGROUNDS:
            sites = results[fid]["campsites"]
            row.append(pct(sum(is_filled(s.get(field)) for s in sites), len(sites)))
        lines.append(f"| {field} | " + " | ".join(row) + " |")

    # Attributes (e.g. "Max Num of People") are stored as a list of name/value pairs.
    attr_names = sorted({a["AttributeName"] for fid in CAMPGROUNDS
                         for s in results[fid]["campsites"] for a in s.get("ATTRIBUTES") or []})
    lines += [
        "",
        "## Campsite attributes",
        "",
        "Share of campsites that have each attribute (and share where it is 0).",
        "",
        "| Attribute | " + " | ".join(name for _, name in CAMPGROUNDS.values()) + " |",
        "|---|" + "---|" * len(CAMPGROUNDS),
    ]
    for attr in attr_names:
        row = []
        for fid in CAMPGROUNDS:
            sites = results[fid]["campsites"]
            values = [next((a["AttributeValue"] for a in s.get("ATTRIBUTES") or []
                            if a["AttributeName"] == attr), None) for s in sites]
            have = sum(is_filled(v) for v in values)
            zeros = sum(str(v).strip() == "0" for v in values)
            cell = pct(have, len(sites))
            if zeros:
                cell += f" (zero: {pct(zeros, len(sites))})"
            row.append(cell)
        lines.append(f"| {attr} | " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    key = load_api_key()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    results = {}
    for fid, (park, name) in CAMPGROUNDS.items():
        print(f"Downloading {name} ({park}, RIDB {fid})...")
        facility = get(f"/facilities/{fid}", key, full="true")
        campsites = fetch_campsites(fid, key)
        meta = {"source": f"{BASE_URL}/facilities/{fid}", "fetched_at": fetched_at, "park": park}
        (OUT_DIR / f"facility_{fid}.json").write_text(
            json.dumps({"_meta": meta, "data": facility}, indent=2), encoding="utf-8")
        (OUT_DIR / f"campsites_{fid}.json").write_text(
            json.dumps({"_meta": {**meta, "source": meta["source"] + "/campsites"}, "data": campsites},
                       indent=2), encoding="utf-8")
        results[fid] = {"facility": facility, "campsites": campsites}
        print(f"   {len(campsites)} campsites")
    (OUT_DIR / "field_report.md").write_text(build_report(results, fetched_at), encoding="utf-8")
    print(f"Done. Files are in {OUT_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
