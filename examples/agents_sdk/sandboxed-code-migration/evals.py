"""Check a local migration bundle. Never execute commands or code from it."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agents.apply_diff import apply_diff

EXAMPLE_ROOT = Path(__file__).resolve().parent
TEST_COMMAND = "python -m unittest discover -s tests -t ."
# Only these checked-in files may supply input to the patch reader.
SERVICES = {
    "support_reply_service": ("customer_support_bot", "replies"),
    "case_summary_service": ("case_summary_service", "summaries"),
}


def read_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular file at {path}.")
    return path.read_text(encoding="utf-8")


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # A later "passed" must never hide an earlier "failed" for the same field.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field in JSON artifact.")
    return fields


def read_json(path: Path) -> dict[str, Any]:
    payload = json.loads(read_file(path), object_pairs_hook=unique_fields)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def check_patch(task_name: str, patch: str, changed_files: list[str]) -> None:
    """Reconstruct edits to the four known fixture files in memory."""
    package, module = SERVICES[task_name]
    client = f"repo/{package}/client.py"
    expected = {
        client,
        f"repo/{package}/{module}.py",
        "repo/tests/test_client.py",
        f"repo/tests/test_{module}.py",
    }
    if (
        not isinstance(changed_files, list)
        or not all(isinstance(path, str) for path in changed_files)
        or sorted(changed_files) != sorted(expected)
    ):
        raise ValueError("Expected the two application files and their two tests.")

    # Match the SDK's line boundaries. Other Unicode separators are file content.
    lines = patch.split("\n")
    if not lines or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("Expected one complete apply_patch patch.")
    updates: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines[1:-1]:
        if line.startswith("*** ") and line != "*** End of File":
            name = line.removeprefix("*** Update File: ")
            if name not in expected or name in updates:
                raise ValueError("Expected one update per fixture file.")
            current = []
            updates[name] = current
        elif current is not None:
            current.append(line)
            if line == "*** End of File":
                current = None
        else:
            raise ValueError("Expected a file update before the edit.")
    if updates.keys() != expected:
        raise ValueError("Patch and changed files disagree.")

    for name, diff in updates.items():
        source = EXAMPLE_ROOT / "repo_fixtures" / task_name / name.removeprefix("repo/")
        original = read_file(source)
        try:
            # The SDK consumes one final LF. Preserve any blank context before it.
            updated = apply_diff(original, "\n".join(diff) + "\n")
        except ValueError:
            raise ValueError(f"Patch does not apply to {name}.") from None
        if updated == original:
            raise ValueError(f"No change to {name}.")
        if name == client and (
            "responses.create" not in updated
            or ".output_text" not in updated
            or "chat.completions.create" in updated
        ):
            raise ValueError("Expected the client to use Responses and output_text.")


def validate_migration_artifacts(
    output_dir: Path, *, task_name: str | None = None
) -> dict[str, Any]:
    if output_dir.is_symlink() or not output_dir.is_dir():
        raise ValueError("Expected a local task directory.")
    task_name = task_name or output_dir.name
    if task_name not in SERVICES:
        raise ValueError("Choose a bundled service directory.")
    package, _ = SERVICES[task_name]
    result = read_json(output_dir / "migration_result.json")
    for stage, command in (
        ("baseline_test", TEST_COMMAND),
        ("check", f"python -m compileall -q {package} tests"),
        ("final_test", TEST_COMMAND),
    ):
        if result.get(f"{stage}_command") != command:
            raise ValueError(f"Unexpected {stage} command. Check the migration brief.")
        if result.get(f"{stage}_result") != "passed":
            raise ValueError(f"Missing an explicit pass for {stage}. Check the report.")

    for key, filename in (
        ("migration_patch", "migration.patch"),
        ("migration_report", "migration_report.md"),
    ):
        text = result.get(key)
        if (
            not isinstance(text, str)
            or not text.strip()
            or read_file(output_dir / filename) != text.strip() + "\n"
        ):
            raise ValueError(f"{filename} is empty or disagrees with the result.")
    check_patch(
        task_name, result["migration_patch"].strip(), result.get("changed_files", [])
    )
    report = result["migration_report"].lower()
    if "responses" not in report or "test" not in report:
        raise ValueError("Expected a report covering Responses and tests.")
    audit = read_file(output_dir / "migration_audit.jsonl")
    events = [
        json.loads(line, object_pairs_hook=unique_fields)
        for line in audit.split("\n")
        if line.strip()
    ]
    if (
        not events
        or not all(isinstance(event, dict) for event in events)
        or events[-1].get("event") != "host_artifacts_written"
    ):
        raise ValueError("Expected the host to finish writing the artifacts.")
    return result


def validate_output_root(output_dir: Path) -> None:
    batch = output_dir / "batch_summary.json"
    if not batch.exists() and not batch.is_symlink():
        validate_migration_artifacts(output_dir)
        return

    tasks = read_json(batch).get("task_summaries")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("Expected one or more task summaries.")
    seen: set[str] = set()
    for summary in tasks:
        if not isinstance(summary, dict):
            raise ValueError("Expected a task summary object.")
        name = summary.get("task_name")
        if not isinstance(name, str) or name not in SERVICES or name in seen:
            raise ValueError("Unknown or duplicate task in the batch summary.")
        seen.add(name)
        # Resolve from the caller's directory. Never open a path supplied by the summary.
        task_dir = output_dir.absolute() / name
        for key, path in (
            ("output_dir", task_dir),
            ("report_path", task_dir / "migration_report.md"),
            ("patch_path", task_dir / "migration.patch"),
        ):
            if summary.get(key) != str(path):
                raise ValueError(f"Unexpected {key} for {name}.")
        result = validate_migration_artifacts(task_dir, task_name=name)
        for key in ("changed_files", "final_test_result"):
            if summary.get(key) != result[key]:
                raise ValueError(f"Batch summary disagrees with {name} on {key}.")
    if seen != {name for name in SERVICES if (output_dir / name).exists()}:
        raise ValueError("A service directory is missing from the batch summary.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Check the two bundled migration fixtures."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=EXAMPLE_ROOT / "outputs",
        help="A campaign directory or one of its service directories.",
    )
    args = parser.parse_args()
    try:
        validate_output_root(args.output_dir)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Artifact check failed: {exc}") from None
    print(
        "Artifact checks passed. Review the patches and rerun tests in a fresh sandbox."
    )


if __name__ == "__main__":
    main()
