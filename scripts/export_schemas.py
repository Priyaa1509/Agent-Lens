"""Regenerate the published JSON Schemas in schemas/ from the code.

Run after changing a model:  python scripts/export_schemas.py
A test fails if the committed files and the code disagree.
"""

from __future__ import annotations

import json
from pathlib import Path

from agentlens.schemas_export import SCHEMAS, schema_for

OUT = Path(__file__).resolve().parent.parent / "schemas"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name in SCHEMAS:
        path = OUT / f"{name}.schema.json"
        path.write_text(
            json.dumps(schema_for(name), indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"wrote {path.relative_to(OUT.parent)}")


if __name__ == "__main__":
    main()
