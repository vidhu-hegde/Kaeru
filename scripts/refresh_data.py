"""Weekly data refresh: download RIDB and NPS again, rebuild the tables, report what changed.

Run from the project folder once a week (needs RIDB_API_KEY and NPS_API_KEY in .env):
    python scripts/refresh_data.py
    python scripts/refresh_data.py --offline   # no download: rebuild from data/raw and compare

What it does:
1. Keeps a copy of the current raw downloads and clean tables.
2. Downloads RIDB (campgrounds + campsites) and NPS (campgrounds) again, and rebuilds
   data/clean/ (campgrounds.csv, campsites.csv, sources.csv, peak_seasons.csv, data_quality.md).
3. Sanity check: if a campground lost all its sites, or more than 10% of them, or the download
   failed, the old files are put back and nothing changes (exit code 2). A bad download never
   replaces good data.
4. Compares old and new tables and writes data/clean/refresh_report.md: campgrounds whose values
   changed (fees, season dates, closures, peak dates...), campsites added or removed, and
   campsite changes. Renamed sites and changed `max_people` are flagged first, because the
   Confirmation Reader checks booking emails against them (Sahana, #58).
   Exit code 1 when something changed, 0 when nothing did, so a scheduler can notice.

After a refresh that changed something, a running app should re-read the tables: restart it, or
call agents.intake.data.refresh() and agents.reader.checks.refresh().
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from common import ROOT

CLEAN = ROOT / "data" / "clean"
RAW_DIRS = [ROOT / "data" / "raw" / "ridb", ROOT / "data" / "raw" / "nps"]
CLEAN_FILES = [
    "campgrounds.csv",
    "campsites.csv",
    "sources.csv",
    "peak_seasons.csv",
    "campground_closures.csv",
    "data_quality.md",
]
REPORT = CLEAN / "refresh_report.md"
MAX_SITE_LOSS = 0.10  # more than 10% of a campground's sites gone = suspicious download
# Columns that change on every download and say nothing about the campground itself.
IGNORE = {"fetched_at", "source_url"}
# Campsite changes that matter most to other agents, shown first.
IMPORTANT_SITE_FIELDS = ("site_name", "max_people", "reservable", "site_type")


def read_rows(path: Path, key: str) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return {r[key]: r for r in csv.DictReader(f)}


def compare(
    old: dict[str, dict[str, str]], new: dict[str, dict[str, str]]
) -> tuple[list[str], list[str], dict[str, dict[str, tuple[str, str]]]]:
    """(added keys, removed keys, {key: {column: (old, new)}}) between two tables."""
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed: dict[str, dict[str, tuple[str, str]]] = {}
    for k in sorted(set(old) & set(new)):
        diff = {
            col: (old[k].get(col, ""), new[k].get(col, ""))
            for col in sorted(set(old[k]) | set(new[k]))
            if col not in IGNORE and old[k].get(col, "") != new[k].get(col, "")
        }
        if diff:
            changed[k] = diff
    return added, removed, changed


def suspicious(
    old_sites: dict[str, dict[str, str]], new_sites: dict[str, dict[str, str]]
) -> list[str]:
    """Reasons the new download looks broken (a campground lost all or many of its sites)."""
    problems = []
    for cg in sorted({r["campground_id"] for r in old_sites.values()}):
        before = sum(r["campground_id"] == cg for r in old_sites.values())
        after = sum(r["campground_id"] == cg for r in new_sites.values())
        if after == 0 or (before - after) / before > MAX_SITE_LOSS:
            problems.append(f"campground {cg}: {before} sites before, {after} now")
    return problems


def short(text: str, n: int = 80) -> str:
    text = text.replace("\n", " ").replace("|", "/")
    return text if len(text) <= n else text[: n - 1] + "…"


def report(
    when: str,
    camp: tuple[list[str], list[str], dict],
    sites: tuple[list[str], list[str], dict],
    peaks: tuple[list[str], list[str], dict],
    old_sites: dict[str, dict[str, str]],
    new_sites: dict[str, dict[str, str]],
) -> tuple[str, bool]:
    c_add, c_rem, c_chg = camp
    s_add, s_rem, s_chg = sites
    p_add, p_rem, p_chg = peaks
    anything = any((c_add, c_rem, c_chg, s_add, s_rem, s_chg, p_add, p_rem, p_chg))
    lines = [
        "# Weekly data refresh report",
        "",
        f"Refreshed {when} by `python scripts/refresh_data.py`. Compares the tables before and",
        (
            "after downloading RIDB and NPS again. Columns that change every download "
            f"({', '.join(sorted(IGNORE))}) are ignored."
        ),
        "",
        "## Summary",
        "",
        f"- Campgrounds changed: {len(c_chg)} (added {len(c_add)}, removed {len(c_rem)})",
        f"- Campsites added: {len(s_add)}, removed: {len(s_rem)}, changed: {len(s_chg)}",
        f"- Peak seasons added: {len(p_add)}, removed: {len(p_rem)}, changed: {len(p_chg)}",
        "",
    ]
    if not anything:
        lines += ["**Nothing changed.**", ""]
        return "\n".join(lines), False

    important = {
        k: {c: v for c, v in d.items() if c in IMPORTANT_SITE_FIELDS}
        for k, d in s_chg.items()
    }
    important = {k: d for k, d in important.items() if d}
    if important or s_rem:
        lines += [
            "## Check first: sites renamed, removed or with a new group size",
            "",
            "The Confirmation Reader (`agents/reader/checks.py`) and Intake check booking emails",
            "and group sizes against these.",
            "",
            "| Campsite ID | Campground | Field | Before | After |",
            "|---|---|---|---|---|",
        ]
        for k, d in important.items():
            for col, (a, b) in d.items():
                lines.append(
                    f"| {k} | {new_sites[k]['campground_id']} | {col} | {a} | {b} |"
                )
        for k in s_rem:
            lines.append(
                f"| {k} | {old_sites[k]['campground_id']} | (removed) | "
                f"{old_sites[k]['site_name']} | |"
            )
        lines.append("")
    if c_chg or c_add or c_rem:
        lines += [
            "## Campgrounds",
            "",
            "| Campground | Field | Before | After |",
            "|---|---|---|---|",
        ]
        for k, d in c_chg.items():
            for col, (a, b) in d.items():
                lines.append(f"| {k} | {col} | {short(a)} | {short(b)} |")
        for k in c_add:
            lines.append(f"| {k} | (added) | | |")
        for k in c_rem:
            lines.append(f"| {k} | (removed) | | |")
        lines.append("")
    if p_chg or p_add or p_rem:
        lines += [
            "## Peak seasons",
            "",
            "| Park and year | Field | Before | After |",
            "|---|---|---|---|",
        ]
        for k, d in p_chg.items():
            for col, (a, b) in d.items():
                lines.append(f"| {k} | {col} | {short(a)} | {short(b)} |")
        for k in p_add:
            lines.append(f"| {k} | (added) | | |")
        for k in p_rem:
            lines.append(f"| {k} | (removed) | | |")
        lines.append("")
    if s_add:
        lines += [f"## Campsites added ({len(s_add)})", ""]
        lines += [
            f"- {k}: {new_sites[k]['site_name']} (campground {new_sites[k]['campground_id']})"
            for k in s_add
        ]
        lines.append("")
    other = {
        k: {c: v for c, v in d.items() if c not in IMPORTANT_SITE_FIELDS}
        for k, d in s_chg.items()
    }
    other = {k: d for k, d in other.items() if d}
    if other:
        lines += [
            f"## Other campsite changes ({len(other)} sites)",
            "",
            "| Campsite ID | Field | Before | After |",
            "|---|---|---|---|",
        ]
        for k, d in other.items():
            for col, (a, b) in d.items():
                lines.append(f"| {k} | {col} | {short(a)} | {short(b)} |")
        lines.append("")
    lines += [
        "## After this refresh",
        "",
        (
            "- Restart the app, or call `agents.intake.data.refresh()` and "
            "`agents.reader.checks.refresh()`, so they read the new tables."
        ),
        (
            "- The Postgres database does NOT pick this up by itself: `db/init/` only runs on a "
            "fresh volume, so run `docker compose down -v` then `docker compose up` to reload "
            "`data/clean/` (Rodrigo, #75). The agents read the CSV files directly."
        ),
        "",
    ]
    return "\n".join(lines), True


def peak_key(r: dict[str, str]) -> str:
    return f"{r['park_code']} {r['year']}"


def read_peaks(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return {peak_key(r): r for r in csv.DictReader(f)}


def closure_key(r: dict[str, str]) -> str:
    return f"{r['name']} {r['starts_on']}"


def read_closures(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return {closure_key(r): r for r in csv.DictReader(f)}


def closures_section(
    old: dict[str, dict[str, str]], new: dict[str, dict[str, str]]
) -> tuple[str, bool]:
    """Report lines for campground closures announced, ended or changed (all of them, #88)."""
    added, removed, changed = compare(old, new)
    if not (added or removed or changed):
        return "", False
    lines = [
        "## Campground closures (every announced closure)",
        "",
        "| Closure | Change | Details |",
        "|---|---|---|",
    ]
    for k in added:
        r = new[k]
        lines.append(
            f"| {k} | announced | {r['closure_name']}: {r['starts_on']} to {r['ends_on']} |"
        )
    for k in removed:
        lines.append(f"| {k} | gone (ended or withdrawn) | {old[k]['closure_name']} |")
    for k, d in changed.items():
        details = "; ".join(f"{c}: {a} -> {b}" for c, (a, b) in d.items())
        lines.append(f"| {k} | changed | {short(details)} |")
    return "\n".join(lines) + "\n", True


def run(offline: bool) -> int:
    old_closures = read_closures(CLEAN / "campground_closures.csv")
    backup = Path(tempfile.mkdtemp(prefix="trailmate_refresh_"))
    for d in RAW_DIRS:
        if d.exists():
            shutil.copytree(d, backup / "raw" / d.name)
    (backup / "clean").mkdir()
    for name in CLEAN_FILES:
        if (CLEAN / name).exists():
            shutil.copy2(CLEAN / name, backup / "clean" / name)

    old_camp = read_rows(CLEAN / "campgrounds.csv", "campground_id")
    old_sites = read_rows(CLEAN / "campsites.csv", "campsite_id")
    old_peaks = read_peaks(CLEAN / "peak_seasons.csv")

    def restore(reason: str) -> int:
        # Put every file back as it was, and remove files that did not exist before
        # (e.g. a first peak_seasons.csv; Francesca, #75).
        for d in RAW_DIRS:
            shutil.rmtree(d, ignore_errors=True)
            if (backup / "raw" / d.name).exists():
                shutil.copytree(backup / "raw" / d.name, d)
        for name in CLEAN_FILES:
            if (backup / "clean" / name).exists():
                shutil.copy2(backup / "clean" / name, CLEAN / name)
            else:
                (CLEAN / name).unlink(missing_ok=True)
        print(f"Refresh stopped, old data kept: {reason}")
        return 2

    try:
        if not offline:
            import fetch_nps
            import fetch_ridb

            fetch_ridb.main()
            fetch_nps.main()
        import build_campground_tables

        build_campground_tables.main()
    # Any failure (network, bad answer, build error) must not leave half-new data behind.
    except (Exception, SystemExit) as e:  # noqa: BLE001
        return restore(f"download or build failed: {e}")

    new_camp = read_rows(CLEAN / "campgrounds.csv", "campground_id")
    new_sites = read_rows(CLEAN / "campsites.csv", "campsite_id")
    new_peaks = read_peaks(CLEAN / "peak_seasons.csv")
    if old_sites and (problems := suspicious(old_sites, new_sites)):
        return restore("suspicious download: " + "; ".join(problems))

    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    text, changed = report(
        when,
        compare(old_camp, new_camp),
        compare(old_sites, new_sites),
        compare(old_peaks, new_peaks),
        old_sites,
        new_sites,
    )
    closures_text, closures_changed = closures_section(
        old_closures, read_closures(CLEAN / "campground_closures.csv")
    )
    if closures_changed:
        text = text.replace("**Nothing changed.**\n", "") + "\n" + closures_text
        changed = True
    REPORT.write_text(text, encoding="utf-8")
    shutil.rmtree(backup, ignore_errors=True)
    print(text.split("## Summary")[1].split("\n\n## ")[0].strip())
    print(f"Report: {REPORT.relative_to(ROOT)}")
    return 1 if changed else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--offline",
        action="store_true",
        help="no download: rebuild from data/raw and compare",
    )
    sys.exit(run(parser.parse_args().offline))


if __name__ == "__main__":
    main()
