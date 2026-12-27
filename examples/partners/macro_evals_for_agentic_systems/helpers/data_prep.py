"""Join the bundled simulation by run ID without extracting the archive."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

DATA = Path(__file__).resolve().parents[1] / "data"
# Only handoffs from this reviewed synthetic archive may reach the live example.
ARCHIVE_SHA256 = "c0c1b6e3e2eacfaa712c47777cd9ffc160cea2a47d4dc1e7ba166e72d7ccad3d"


@dataclass(frozen=True)
class Trace:
    run_id: str
    scenario: str
    handoffs: tuple[str, ...]
    window: tuple[str, ...]
    # None means ungraded. An empty tuple means all saved checks passed.
    failures: tuple[str, ...] | None


def records(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def index(rows: list[dict]) -> dict[str, dict]:
    by_id = {}
    for row in rows:
        run_id = row["run_id"]
        if not isinstance(run_id, str) or not run_id or run_id in by_id:
            raise ValueError("Missing or repeated run ID.")
        by_id[run_id] = row
    return by_id


def checked_grades(runs: dict, labels: list[dict]) -> dict[str, tuple[str, ...]]:
    grades = index(labels)
    if grades.keys() != runs.keys():
        raise ValueError("Grade coverage does not match the trace inventory.")
    result = {}
    for key, grade in grades.items():
        checks = grade["promptfoo_failed_checks"]
        if (
            not isinstance(checks, list)
            or any(not isinstance(c, str) or not c for c in checks)
            or len(checks) != len(set(checks))
            or grade["promptfoo_pass"] is not (not checks)
            or grade["case_type"] != runs[key]["scenario_family"]
        ):
            raise ValueError("Inconsistent saved grade.")
        result[key] = tuple(checks)
    return result


def timestamp(event: dict) -> datetime:
    value = datetime.fromisoformat(event["timestamp"])
    if value.tzinfo is None:
        raise ValueError("Expected a timestamp with a UTC offset.")
    return value


def trace_events(bundle: dict, run: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Keep a narrow inspection window, separate from the clustering features."""
    if (
        bundle["run"]["run_id"] != run["run_id"]
        or bundle["run"]["trace_id"] != run["trace_id"]
    ):
        raise ValueError("Mismatched bundle.")
    handoffs = []
    first_warning = None
    # Independent branches can interleave. Use time for inspection only.
    events = [e for e in bundle["events"] if e["event_type"] in ("handoff", "status")]
    for event in sorted(events, key=timestamp):
        if event["run_id"] != run["run_id"] or event["trace_id"] != run["trace_id"]:
            raise ValueError("Mismatched event.")
        if event["event_type"] == "handoff":
            handoffs.append(f"{event['source_agent']} to {event['target_agent']}")
        elif event["status"] in ("warning", "error") and first_warning is None:
            first_warning = (*handoffs[-3:], event["status"])
    if not handoffs:
        raise ValueError("No handoffs to compare.")
    return tuple(handoffs), first_warning or (*handoffs[-3:], "no warning or error")


def load_traces(graded: bool = True) -> tuple[list[Trace], int]:
    results = records(DATA / "trace_results.jsonl")
    errors = [r for r in results if r["status"] == "runner_error"]
    if (
        len(results) != 1000
        or len(errors) != 8
        or any(r["run_id"] or r["bundle_path"] for r in errors)
    ):
        raise ValueError("Unexpected simulation coverage.")
    runs = index([r for r in results if r["status"] != "runner_error"])
    grades = checked_grades(runs, records(DATA / "eval_labels.jsonl")) if graded else {}
    traces = []
    with (DATA / "trace_bundles.zip").open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Use the packaged synthetic archive.")
        source.seek(0)
        with ZipFile(source) as archive:
            names = {key: f"trace_bundles/{key}.json" for key in runs}
            if Counter(archive.namelist()) != Counter(names.values()):
                raise ValueError("Bundle coverage does not match the trace inventory.")
            for key, run in runs.items():
                handoffs, window = trace_events(
                    json.loads(archive.read(names[key])), run
                )
                traces.append(
                    Trace(
                        key, run["scenario_family"], handoffs, window, grades.get(key)
                    )
                )
    return traces, len(errors)
