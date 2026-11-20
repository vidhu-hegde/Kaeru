"""Typical weather by month for each park: NOAA 1991-2020 climate normals (issue #20).

Run from the project folder (no key needed):
    python scripts/fetch_climate.py

For trips more than ~7 days away there is no forecast yet, so Safety can do an early check on
typical weather for that month (Supriya's idea on #20). This is NOT a forecast and never goes
into `Conditions`.

Source: the ACIS web service of NOAA's Regional Climate Centers (data.rcc-acis.org), which serves
the official NOAA 1991-2020 normals. (NOAA's own normals file server answered "503 maintenance"
and "404" on 2026-11-18, so ACIS is used; the numbers are the same NOAA normals.)

- Average high, average low, average precipitation: the official 1991-2020 normals.
- Wet days (precipitation >= 0.10 in): NOAA has no official normal we can get for this, so it is
  calculated here from the same station's monthly counts for 1991-2020, skipping any month with
  more than 3 missing days. `wet_days_years` says how many years each average uses.
- Hot days (high >= 90 F): same method, from the daily highs (Supriya on #74: Yosemite's July
  average high is 89.2 F, just under the heat line, but many July days go over it).
  `days_90f_years` says how many years each average uses.

Stations (the NOAA normals station inside each park):
- Yosemite: YOSEMITE PARK HEADQUARTERS (USC00049855), Yosemite Valley, 4,018 ft
- Acadia: ACADIA NATIONAL PARK (USC00170100), near park headquarters, 470 ft
Summits are colder and windier than these stations; the table says the station elevation.

Writes the raw answers to data/raw/acis/ and the table to data/clean/climate_by_month.csv.
"""

from __future__ import annotations

import csv
import json
import time
import urllib.request
from datetime import UTC, datetime

from common import ROOT

URL = "https://data.rcc-acis.org/StnData"
USER_AGENT = "trip-copilot-class-project"
STATIONS = {
    "yose": "USC00049855",
    "acad": "USC00170100",
}
MAX_MISSING_DAYS = 3
RAW = ROOT / "data" / "raw" / "acis"
OUT = ROOT / "data" / "clean" / "climate_by_month.csv"


def acis(query: dict) -> dict:
    req = urllib.request.Request(
        URL,
        data=json.dumps(query).encode(),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.load(resp)
    if "error" in data:
        raise SystemExit(f"ACIS error: {data['error']}")
    return data


def normals_query(sid: str) -> dict:
    """Official 1991-2020 monthly normals (ACIS returns them as one sample year)."""
    return {
        "sid": sid,
        "sdate": "2020-01",
        "edate": "2020-12",
        "meta": "name,ll,elev,sids",
        "elems": [
            {
                "name": "maxt",
                "interval": "mly",
                "duration": "mly",
                "reduce": "mean",
                "normal": "91",
            },
            {
                "name": "mint",
                "interval": "mly",
                "duration": "mly",
                "reduce": "mean",
                "normal": "91",
            },
            {
                "name": "pcpn",
                "interval": "mly",
                "duration": "mly",
                "reduce": "sum",
                "normal": "91",
            },
        ],
    }


def counts_query(sid: str) -> dict:
    """Per month, 1991-2020: days with >= 0.10 in of precipitation, and days with a high >= 90 F."""
    return {
        "sid": sid,
        "sdate": "1991-01",
        "edate": "2020-12",
        "elems": [
            {
                "name": "pcpn",
                "interval": "mly",
                "duration": "mly",
                "reduce": "cnt_ge_0.10",
                "maxmissing": MAX_MISSING_DAYS,
            },
            {
                "name": "maxt",
                "interval": "mly",
                "duration": "mly",
                "reduce": "cnt_ge_90",
                "maxmissing": MAX_MISSING_DAYS,
            },
        ],
    }


def number(text: str) -> float:
    if text in ("M", "", None):
        raise SystemExit(f"ACIS normal is missing ({text!r}); not guessing a value")
    return float(text)


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    rows = []
    for park, sid in STATIONS.items():
        normals = acis(normals_query(sid))
        time.sleep(1)
        counted = acis(counts_query(sid))
        time.sleep(1)
        (RAW / f"climate_{sid}.json").write_text(
            json.dumps(
                {
                    "_meta": {"source": URL, "station": sid, "fetched_at": fetched_at},
                    "normals_query": normals_query(sid),
                    "normals": normals,
                    "counts_query": counts_query(sid),
                    "counts": counted,
                }
            ),
            encoding="utf-8",
        )
        wet: dict[int, list[float]] = {m: [] for m in range(1, 13)}
        hot: dict[int, list[float]] = {m: [] for m in range(1, 13)}
        for ym, wet_days, hot_days in counted["data"]:
            if wet_days not in ("M", ""):
                wet[int(ym[5:7])].append(float(wet_days))
            if hot_days not in ("M", ""):
                hot[int(ym[5:7])].append(float(hot_days))
        meta = normals["meta"]
        for ym, high, low, precip in normals["data"]:
            month = int(ym[5:7])
            years, hot_years = wet[month], hot[month]
            if not years or not hot_years:
                raise SystemExit(f"{sid}: no complete months for {month}; not guessing")
            rows.append(
                {
                    "park_code": park,
                    "month": month,
                    "avg_high_f": number(high),
                    "avg_low_f": number(low),
                    "avg_precip_in": number(precip),
                    "avg_wet_days": round(sum(years) / len(years), 1),
                    "wet_days_years": len(years),
                    "avg_days_90f": round(sum(hot_years) / len(hot_years), 1),
                    "days_90f_years": len(hot_years),
                    "period": "1991-2020",
                    "station_id": sid,
                    "station_name": meta["name"],
                    "station_elev_ft": round(float(meta["elev"])),
                    "source": (
                        "NOAA 1991-2020 climate normals via ACIS (data.rcc-acis.org); "
                        "wet days (>= 0.10 in) and days >= 90 F averaged from ACIS "
                        "monthly counts"
                    ),
                    "fetched_at": fetched_at,
                }
            )
        print(f"{park}: {meta['name']} ({sid}), {len(normals['data'])} months")
    with OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
