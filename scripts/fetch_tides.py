"""Tide predictions for the Bar Island crossing, from NOAA Tides and Currents.

Run from the project folder (no key needed):
    python scripts/fetch_tides.py

Tides are astronomical, so NOAA publishes the high and low tide times years ahead. One request
per month for station 8413320 (Bar Harbor, ME, right at the Bar Island gravel bar) covers
Nov 2026 to Dec 2027. Writes the raw answers to data/raw/noaa/ and the table the tools read to
data/clean/tides_bar_harbor.csv (time in local Bar Harbor time with its UTC offset).
"""

from __future__ import annotations

import csv
import json
import time
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from common import ROOT

URL = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
STATION = "8413320"  # Bar Harbor, ME
STATION_NAME = "Bar Harbor, ME (NOAA 8413320)"
TZ = ZoneInfo("America/New_York")
FIRST_MONTH, LAST_MONTH = date(2026, 11, 1), date(2027, 12, 1)
RAW = ROOT / "data" / "raw" / "noaa"
OUT = ROOT / "data" / "clean" / "tides_bar_harbor.csv"


def months(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        out.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def fetch_month(first: date) -> list[dict]:
    params = {
        "product": "predictions",
        "station": STATION,
        "begin_date": first.strftime("%Y%m%d"),
        "end_date": month_end(first).strftime("%Y%m%d"),
        "datum": "MLLW",
        "time_zone": "lst_ldt",  # local standard/daylight time at the station
        "interval": "hilo",
        "units": "english",
        "format": "json",
        "application": "trip_copilot_class_project",
    }
    req = urllib.request.Request(f"{URL}?{urllib.parse.urlencode(params)}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    if "predictions" not in data:
        raise SystemExit(f"NOAA error for {first:%Y-%m}: {data.get('error', data)}")
    return data["predictions"]


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    rows = []
    for first in months(FIRST_MONTH, LAST_MONTH):
        preds = fetch_month(first)
        (RAW / f"tides_{STATION}_{first:%Y-%m}.json").write_text(
            json.dumps(
                {
                    "_meta": {
                        "source": URL,
                        "station": STATION,
                        "fetched_at": fetched_at,
                    },
                    "data": preds,
                }
            ),
            encoding="utf-8",
        )
        for p in preds:
            local = datetime.strptime(p["t"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
            rows.append(
                {
                    "time": local.isoformat(),
                    "type": {"H": "high", "L": "low"}[p["type"]],
                    "height_ft": round(float(p["v"]), 2),
                    "station": STATION_NAME,
                    "source": "NOAA Tides and Currents predictions (MLLW)",
                    "fetched_at": fetched_at,
                }
            )
        print(f"{first:%Y-%m}: {len(preds)} high and low tides")
        time.sleep(1)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} tides to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
