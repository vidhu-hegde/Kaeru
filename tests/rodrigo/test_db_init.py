"""db/init/ must match Hussain's CSVs, so the database loads them on first start."""

from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLES_SQL = (ROOT / "db" / "init" / "001_reference_tables.sql").read_text(
    encoding="utf-8"
)
LOAD_SQL = (ROOT / "db" / "init" / "002_load_clean_data.sql").read_text(
    encoding="utf-8"
)
COPY = re.compile(
    r"^\\copy (\w+) \(([^)]*)\) FROM '/data/clean/(\w+)\.csv'", re.MULTILINE
)


def table_columns(table: str) -> set[str]:
    body = re.search(
        rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", TABLES_SQL, re.DOTALL
    )
    assert body, f"no CREATE TABLE for {table}"
    cols = set()
    for line in body.group(1).splitlines():
        name = line.strip().split(" ")[0].strip('"')
        if (
            name
            and not name.startswith("--")
            and name.upper() not in ("PRIMARY", "FOREIGN")
        ):
            cols.add(name)
    return cols


def test_loader_is_sql_not_a_script():
    # Docker on a Mac can refuse to run a .sh from a mounted folder; .sql runs through psql.
    assert not list((ROOT / "db" / "init").glob("*.sh"))
    assert "\\set ON_ERROR_STOP off" in LOAD_SQL  # a bad CSV must not stop the database


def test_every_csv_loads_with_its_own_header():
    copies = COPY.findall(LOAD_SQL)
    assert {t for t, _, _ in copies} == {
        "campgrounds",
        "campsites",
        "sources",
        "trails",
    }
    for table, cols, csv_name in copies:
        assert table == csv_name
        listed = [c.strip().strip('"') for c in cols.split(",")]
        with (ROOT / "data" / "clean" / f"{csv_name}.csv").open(encoding="utf-8") as f:
            header = next(csv.reader(f))
        assert listed == header, f"{table}: update db/init/002 to the new CSV header"
        missing = set(listed) - table_columns(table)
        assert not missing, (
            f"{table}: columns missing from db/init/001: {sorted(missing)}"
        )
