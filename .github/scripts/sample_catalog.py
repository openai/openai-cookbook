"""Validate sample metadata and local references without executing samples."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / ".github/sample-catalog.schema.json"


def validate(entries, root=ROOT):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(entries)
    seen = set()
    for sample in entries:
        entry = sample["entry"]
        if entry in seen:
            raise ValueError(f"Duplicate catalog entry {entry!r}")
        seen.add(entry)
        files = [
            entry,
            sample["source"],
            *(sample["dependencies"] or []),
            *(sample["tests"] or []),
        ]
        for name in filter(None, files):
            path = root / name
            if (
                name != Path(name).as_posix()
                or ".." in Path(name).parts
                or not path.is_file()
                or path.resolve() != path
            ):
                raise ValueError(
                    f"Expected a regular file under examples/ for {name!r}"
                )


def load_catalog():
    entries = json.loads(
        (ROOT / ".github/sample-catalog.json").read_text(encoding="utf-8")
    )
    validate(entries)
    return entries


if __name__ == "__main__":
    print(f"Validated {len(load_catalog())} samples.")
