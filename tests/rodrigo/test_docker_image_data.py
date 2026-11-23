"""The Docker image (Render) must hold every data file the app reads at run time. On Nov 23 the
live Planner crashed ("no elevation profile for yose-mist-vernal") because .dockerignore left
out all of data/raw, including the USGS elevation profiles the Planner needs."""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path

from tools.trail_data import USGS_DIR, trails

ROOT = Path(__file__).resolve().parents[2]


def in_image(relpath: str) -> bool:
    """Docker's rule: the last matching line wins; a `!` line puts the file back."""
    keep = True
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        pattern = line.lstrip("!").rstrip("/")
        parts = relpath.split("/")
        prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
        if any(fnmatch(p, pattern) for p in prefixes):
            keep = negate
    return keep


def test_every_trail_elevation_profile_goes_into_the_image():
    for trail_id in trails():
        path = USGS_DIR / f"{trail_id}.json"
        assert path.exists(), trail_id
        assert in_image(path.relative_to(ROOT).as_posix()), trail_id


def test_other_raw_downloads_and_secrets_stay_out():
    assert not in_image("data/raw/ridb/campsites.json")
    assert not in_image(".env")
    assert in_image("data/clean/trails.csv")
