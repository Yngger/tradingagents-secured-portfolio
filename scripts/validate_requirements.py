"""Validate docs/requirements/requirements.yaml against its JSON schema."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml
from jsonschema import Draft7Validator

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "requirements" / "requirements.yaml"
SCHEMA = ROOT / "docs" / "requirements" / "req-schema.json"


def main() -> int:
    for path in (DOC, SCHEMA):
        if not path.is_file():
            print(f"error: file not found: {path}", file=sys.stderr)
            return 1
    try:
        document = yaml.safe_load(DOC.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        print(f"error: {DOC} is not valid YAML:\n{exc}", file=sys.stderr)
        return 1
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(Draft7Validator(schema).iter_errors(document), key=lambda e: list(e.absolute_path))
    if errors:
        print(f"FAIL: {DOC.name} does not match {SCHEMA.name} ({len(errors)} error(s)):")
        for err in errors:
            location = "$" + "".join(f"[{p!r}]" for p in err.absolute_path)
            print(f"  - {location}: {err.message}")
        return 1
    count = len(document.get("requirements", []))
    print(f"OK: {DOC.name} is valid against {SCHEMA.name} ({count} requirement(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
