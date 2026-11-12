"""The JSON Schema export writes one file per model, and the committed copies are current."""

import json
from pathlib import Path

import schemas
from schemas.export import export_all

COMMITTED = Path(schemas.__file__).resolve().parent / "json"


def test_export_writes_one_file_per_model(tmp_path):
    written = export_all(tmp_path)
    assert sorted(p.name for p in written) == sorted(
        f"{name}.schema.json" for name in schemas.ALL_MODELS
    )
    for path in written:
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["title"] == path.name.removesuffix(".schema.json")
        assert "provenance" in doc["required"]


def test_committed_schema_files_are_up_to_date(tmp_path):
    """If this fails, run `python -m schemas.export` and commit the result."""
    for path in export_all(tmp_path):
        assert (COMMITTED / path.name).read_text(encoding="utf-8") == path.read_text(
            encoding="utf-8"
        ), path.name
