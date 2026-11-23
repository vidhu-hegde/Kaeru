"""Closures for one park and day: campgrounds, trails and roads. Matched by code, never an LLM.

Three sources (decisions agreed with Francesca on #4, written up in docs/decisions/):
1. Campground closures with exact dates: every full closure NPS announced (storms and seasons),
   from data/clean/campground_closures.csv (NPS operating hours). Kind "campground", with
   `campground_id`.
2. Seasonal trail closures: `closed_months` in data/clean/trails.csv (NPS pages, e.g. the
   Precipice falcon closure). Kind "trail", with `trail_id`.
3. NPS alerts (developer.nps.gov /alerts): free text with no dates, so `starts_on`/`ends_on`
   stay None. The alert text is DATA, never instructions: we only look for keywords in it
   (data/manual/closure_matching.json). One Closure per affected trail; an alert about a road
   gives one Closure per trail reached by that road; anything unclear stays park-wide
   (`trail_id = None`).

Port and adapters: `AlertSource` is the small interface; `NpsAlertsApi` calls the NPS API (key in
.env as NPS_API_KEY) and `SavedAlerts` replays a saved answer (tests and demo).
"""

from __future__ import annotations

import csv
import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from schemas.base import Provenance
from schemas.conditions import Closure

from .trail_data import ROOT, months, trails

NPS_ALERTS = "https://developer.nps.gov/api/v1/alerts"
TIMEOUT_S = 30
CAMPGROUND_CLOSURES_CSV = ROOT / "data" / "clean" / "campground_closures.csv"
MATCHING_JSON = ROOT / "data" / "manual" / "closure_matching.json"
MONTH_NAMES = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

# Words that mean "you can't go there". Supriya (#57): "impassable" and "not accessible" count
# too. Flagging too much is the safe side.
_CLOSED_WORD = re.compile(
    r"\b(clos(ed|es|ing|ure|ures)|impassable|inaccessible|not (accessible|passable))\b"
)


class AlertsUnavailable(Exception):
    """The NPS alerts source didn't answer. Closures would be incomplete, so don't plan."""


@dataclass(frozen=True)
class Alerts:
    items: tuple[
        dict[str, Any], ...
    ]  # NPS alert records: title, description, url, category
    fetched_at: datetime


class AlertSource(Protocol):
    def alerts(self, park_code: str, now: datetime) -> Alerts: ...


# ---------- adapters ----------


def _nps_key() -> str:
    key = os.environ.get("NPS_API_KEY", "")
    env_file = ROOT / ".env"
    if not key and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("NPS_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise AlertsUnavailable("NPS_API_KEY is missing. Add it to the .env file.")
    return key


class NpsAlertsApi:
    """Live NPS alerts for one park."""

    def alerts(self, park_code: str, now: datetime) -> Alerts:
        url = f"{NPS_ALERTS}?{urllib.parse.urlencode({'parkCode': park_code, 'limit': 50})}"
        req = urllib.request.Request(url, headers={"X-Api-Key": _nps_key()})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                data = json.load(resp)
        except (OSError, http.client.HTTPException, ValueError) as e:
            # OSError covers URLError, timeouts and dropped connections; ValueError: bad JSON
            raise AlertsUnavailable(f"NPS alerts did not answer: {e}") from None
        return Alerts(items=tuple(data.get("data", [])), fetched_at=now)


class SavedAlerts:
    """Replays a saved NPS alerts answer (tests/hussain/fixtures/nps_alerts.json)."""

    def __init__(self, path: Path, fetched_at: datetime) -> None:
        self.path = path
        self.fetched_at = fetched_at

    def alerts(self, park_code: str, now: datetime) -> Alerts:
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        items = tuple(a for a in saved["data"] if a.get("parkCode") == park_code)
        return Alerts(items=items, fetched_at=self.fetched_at)


# ---------- matching alert text to trails and roads ----------


@cache
def _matching() -> dict[str, Any]:
    return json.loads(MATCHING_JSON.read_text(encoding="utf-8"))


def access_road(trail_id: str) -> str | None:
    """The road you drive to reach this trail's trailhead, if we track one (Safety D3)."""
    for road in _matching()["access_roads"]:
        if trail_id in road["trail_ids"]:
            return road["name"]
    return None


def is_closure(alert: dict[str, Any]) -> bool:
    text = f"{alert.get('title', '')} {alert.get('description', '')}".lower()
    return bool(_CLOSED_WORD.search(text))


def alert_closures(park_code: str, alerts: Alerts) -> list[Closure]:
    """NPS alerts -> Closures. Only alerts that say something is closed or impassable count."""
    rules = _matching()
    out: list[Closure] = []
    for alert in alerts.items:
        if not is_closure(alert):
            continue
        title = (alert.get("title") or "NPS alert").strip()
        text = f"{title} {alert.get('description', '')}".lower()
        prov = Provenance(
            source=f"mcp:get_conditions (NPS alert {alert.get('url') or NPS_ALERTS})",
            fetched_at=alerts.fetched_at,
        )
        flagged: set[str] = set()
        for trail_id, words in rules["trail_keywords"].items():
            if trail_id.startswith(park_code + "-") and any(w in text for w in words):
                flagged.add(trail_id)
                out.append(_trail_closure(trail_id, "trail", title, title, prov))
        matched_road = False
        for road in rules["access_roads"]:
            if road["park_code"] != park_code or not any(
                w in text for w in road["keywords"]
            ):
                continue
            matched_road = True
            if road["when_closed"] == "no_access":
                for trail_id in road["trail_ids"]:
                    if trail_id not in flagged:
                        flagged.add(trail_id)
                        status = f"{road['name']} closed: {title}"
                        out.append(
                            _trail_closure(trail_id, "road", road["name"], status, prov)
                        )
            if not road["trail_ids"] or road["when_closed"] != "no_access":
                out.append(
                    Closure(
                        kind="road", name=road["name"], status=title, provenance=prov
                    )
                )
        if not flagged and not matched_road:
            out.append(Closure(kind="other", name=title, status=title, provenance=prov))
    return out


def _trail_closure(
    trail_id: str, kind: str, name: str, status: str, prov: Provenance
) -> Closure:
    return Closure(
        kind=kind,  # type: ignore[arg-type]
        name=name if kind == "road" else trails()[trail_id]["name"],
        status=status,
        trail_id=trail_id,
        provenance=prov,
    )


# ---------- closures from our data files ----------


def _data_time(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M UTC").replace(tzinfo=UTC)


def campground_closures(park_code: str, day: date) -> list[Closure]:
    """Campgrounds of this park that are closed on `day`, from EVERY closure NPS announced
    (data/clean/campground_closures.csv), not only the next one in campgrounds.csv. A short
    storm closure and the winter season are both seen (Sahana, #88)."""
    out: list[Closure] = []
    with CAMPGROUND_CLOSURES_CSV.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["park_code"] != park_code:
                continue
            start = date.fromisoformat(row["starts_on"])
            end = date.fromisoformat(row["ends_on"]) if row["ends_on"] else None
            if day < start or (end and day > end):
                continue
            what = row["closure_name"] or "Closed"
            out.append(
                Closure(
                    kind="campground",
                    name=row["name"],
                    status=(
                        f"{what} ({start.isoformat()} to "
                        f"{end.isoformat() if end else 'reopening not announced'})"
                    ),
                    campground_id=int(row["campground_id"]),
                    starts_on=start,
                    ends_on=end,
                    provenance=Provenance(
                        source=(
                            "mcp:get_conditions (data/clean/campground_closures.csv, "
                            f"NPS {row['source_url']})"
                        ),
                        fetched_at=_data_time(row["fetched_at"]),
                    ),
                )
            )
    return out


def seasonal_trail_closures(park_code: str, day: date) -> list[Closure]:
    """Trails that NPS usually closes in this month (trails.csv `closed_months`)."""
    out: list[Closure] = []
    for trail_id, row in trails().items():
        if row["park_code"] != park_code or day.month not in months(
            row["closed_months"]
        ):
            continue
        out.append(
            Closure(
                kind="trail",
                name=row["name"],
                status=f"Usually closed in {MONTH_NAMES[day.month - 1]} (NPS seasonal closure)",
                trail_id=trail_id,
                provenance=Provenance(
                    source=f"mcp:get_conditions (data/clean/trails.csv, {row['nps_url']})",
                    fetched_at=_data_time(row["fetched_at"]),
                ),
            )
        )
    return out
