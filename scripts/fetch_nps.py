"""Download National Park Service campground records for our 4 campgrounds.

Run from the project folder:
    python scripts/fetch_nps.py

Needs NPS_API_KEY in the .env file. Writes data/raw/nps/campgrounds_<park>.json.
"""

import json
from datetime import UTC, datetime

from common import CAMPGROUNDS, ROOT, get_json, load_key

OUT_DIR = ROOT / "data" / "raw" / "nps"
BASE_URL = "https://developer.nps.gov/api/v1"


def main() -> None:
    key = load_key("NPS_API_KEY")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    for park_code in sorted({c["park_code"] for c in CAMPGROUNDS.values()}):
        print(f"Downloading NPS campgrounds for {park_code}...")
        data = get_json(
            f"{BASE_URL}/campgrounds", {"X-Api-Key": key}, parkCode=park_code, limit=100
        )
        meta = {
            "source": f"{BASE_URL}/campgrounds?parkCode={park_code}",
            "fetched_at": fetched_at,
        }
        (OUT_DIR / f"campgrounds_{park_code}.json").write_text(
            json.dumps({"_meta": meta, "data": data["data"]}, indent=2),
            encoding="utf-8",
        )
        print(f"   {len(data['data'])} campgrounds")
    print(f"Done. Files are in {OUT_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
