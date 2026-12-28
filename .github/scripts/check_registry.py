"""Validate Cookbook publication metadata without loading the published content."""

import json
import os
from pathlib import Path

import yaml
from jsonschema import Draft7Validator, FormatChecker
from rfc3986_validator import validate_rfc3986

ROOT = Path(__file__).resolve().parents[2]
FORMATS = FormatChecker(formats=["date"])


@FORMATS.checks("uri")
def valid_uri(value):
    # The RFC validator can match just before a trailing newline in a YAML block.
    if not isinstance(value, str):
        return True  # The schema reports type errors separately.
    match = validate_rfc3986(value)
    return match is not None and match.end() == len(value)


class MetadataLoader(yaml.SafeLoader):
    """Require unique string keys before YAML mappings become Python dicts."""

    def compose_node(self, parent, index):
        # An anchor with no end mark is still being parsed. References inside
        # it can form cycles or expand exponentially in schema diagnostics.
        if self.check_event(yaml.AliasEvent) and any(
            anchor.end_mark is None for anchor in self.anchors.values()
        ):
            line = self.peek_event().start_mark.line + 1
            raise ValueError(
                f"line {line}: YAML aliases inside anchors are unsupported"
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = {}
        for index, (key, value) in enumerate(self.construct_pairs(node, deep=True)):
            line = node.value[index][0].start_mark.line + 1
            if not isinstance(key, str):
                raise ValueError(f"line {line}: expected a string key, got {key!r}")
            if key in result:
                raise ValueError(f"line {line}: duplicate key {key!r}")
            result[key] = value
        return result


# Let JSON Schema check the original spelling of quoted and unquoted dates.
MetadataLoader.add_constructor(
    "tag:yaml.org,2002:timestamp", MetadataLoader.construct_scalar
)


def resolve_file(root, name):
    """Check the raw path before normalization can hide an invalid component."""
    if os.path.isabs(name):
        return None
    try:
        if not os.path.isfile(os.path.join(root, name)):
            return None
        relative = (root / name).resolve(strict=True).relative_to(root)
    except (OSError, RuntimeError, ValueError):
        # Includes escapes, symlink loops, invalid names and embedded NULs.
        return None
    if ".git" in relative.parts or ".venv" in relative.parts:
        return None
    return relative.as_posix()


def check_entries(entries, root):
    errors = []
    files = {}
    routes = {}

    def claim(seen, key, location):
        if key in seen:
            errors.append(
                f"registry.yaml{location}: {key!r} already used at {seen[key]}"
            )
        else:
            seen[key] = location

    for index, entry in enumerate(entries):
        location = f"[{index}]"
        name = entry["path"]
        path = resolve_file(root, name)
        if path is None:
            errors.append(
                f"registry.yaml{location}.path: expected a file inside the repository, got {name!r}"
            )
        else:
            claim(files, path, f"{location}.path")

        # Slugs and redirects share one namespace, regardless of entry order.
        claim(routes, entry["slug"], f"{location}.slug")
        for offset, redirect in enumerate(entry.get("redirects", [])):
            claim(routes, redirect, f"{location}.redirects[{offset}]")
    return errors


def check_file(root, name):
    filename = f"{name}.yaml"
    path = root / filename
    try:
        if path.is_symlink() or not path.is_file():
            return [f"{filename}: expected a regular file"]
        with path.open(encoding="utf-8") as stream:
            data = yaml.load(stream, Loader=MetadataLoader)
    except (
        OSError,
        ValueError,
        LookupError,
        OverflowError,
        yaml.YAMLError,
        RecursionError,
    ) as error:
        # PyYAML raises built-in exceptions for malformed tags and Unicode escapes.
        return [f"{filename}: {error}"]

    schema = ROOT / ".github" / f"{name}_schema.json"
    validator = Draft7Validator(
        json.loads(schema.read_text(encoding="utf-8")), format_checker=FORMATS
    )
    errors = [
        f"{filename}{error.json_path[1:]}: {error.message}"
        for error in validator.iter_errors(data)
    ]
    if name == "registry" and not errors:
        errors.extend(check_entries(data, root))
    return errors


def main(root=ROOT):
    errors = check_file(root, "registry") + check_file(root, "authors")
    if errors:
        for error in errors:
            # Keep contributor-controlled text on one line and escape legacy Actions commands.
            print(json.dumps(error)[1:-1].replace("##[", r"\u0023#["))
        return 1
    print("Validated registry.yaml and authors.yaml.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
