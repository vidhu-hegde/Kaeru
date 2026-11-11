"""Small helpers shared by the data scripts."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Our 4 campgrounds, keyed by RIDB facility ID (confirmed by listing campgrounds
# under each park's RIDB RecArea: Yosemite = 2991, Acadia = 2554).
CAMPGROUNDS = {
    232447: {"park": "Yosemite", "park_code": "yose", "name": "Upper Pines"},
    232449: {"park": "Yosemite", "park_code": "yose", "name": "North Pines"},
    232508: {"park": "Acadia", "park_code": "acad", "name": "Blackwoods"},
    234674: {"park": "Acadia", "park_code": "acad", "name": "Seawall"},
}


def load_key(name: str) -> str:
    """Read an API key from the environment, or from the .env file in the project folder."""
    key = os.environ.get(name, "")
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(f"{name}="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit(f"{name} is missing. Add it to the .env file.")
    return key


def get_json(url: str, headers: dict, **params) -> dict:
    """GET a JSON API, retrying a couple of times if we are rate limited."""
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"accept": "application/json", **headers})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise
    raise RuntimeError("unreachable")
