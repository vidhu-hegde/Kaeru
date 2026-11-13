"""Write one JSON Schema file per shared format.

    python -m schemas.export            # writes schemas/json/<Name>.schema.json
    python -m schemas.export --out DIR  # somewhere else

Other teams (and the web app) can validate their data against these files without Python.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import ALL_MODELS

DEFAULT_OUT = Path(__file__).resolve().parent / "json"


def export_all(out_dir: Path) -> list[Path]:
    """Write every schema into out_dir (created if needed) and return the file paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, model in ALL_MODELS.items():
        path = out_dir / f"{name}.schema.json"
        # sorted keys + trailing newline: the same input always gives the same bytes
        path.write_text(
            json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        written.append(path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    for path in export_all(args.out):
        print(path)


if __name__ == "__main__":
    main()
