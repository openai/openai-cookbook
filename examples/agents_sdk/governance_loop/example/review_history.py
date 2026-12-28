"""Reusable audit results and reviewer input. Never interpret the Markdown report as data."""

import json
import re
from pathlib import Path


def save_history(report, topics, decisions, diagnoses, findings, results):
    """Write once, from the rule outputs. Model-generated prose stays in the report."""
    history = {}
    for key, topic in topics.items():
        if topic in history:
            raise ValueError(f"Duplicate topic: {topic}")
        # Take IDs from the validated trials, never from a proposed rerun.
        tested = {role: rows[0]["version"] for role, rows in results[key].items()}
        history[topic] = {
            "attempt": {
                "original": tested["original"],
                "candidate": tested["proposal"],
                "revision": tested.get("reviewed"),
                "recommendation": decisions[key][0],
                "trace_review": diagnoses[key],
                "outcome": findings[key],
            },
            "approved_lesson": None,
            "owner_decision": None,
            "deployment": None,
            "customer_outcome": None,
        }
    with report.with_suffix(".json").open("x", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)
        f.write("\n")


def _tested_change(attempt, version):
    return (
        isinstance(version, str)
        and re.fullmatch(r"[0-9a-f]{64}", version) is not None
        and version != attempt.get("original")
        and version in (attempt.get("candidate"), attempt.get("revision"))
    )


def prior_evidence(topic, ledger):
    """Read only explicitly selected review records. Markdown is for display only."""
    sources = {}
    for report in ledger:
        path = Path(report).with_suffix(".json")
        if not path.is_file():
            raise ValueError(
                f"Missing review record {path}. A Markdown report alone cannot supply decisions."
            )
        history = json.loads(path.read_text(encoding="utf-8"))
        if topic not in history:
            continue
        row = history[topic]
        attempt = row["attempt"]
        owner = row["owner_decision"]
        if owner is not None:
            if (
                owner["decision"] not in ("approve", "decline", "hold")
                or not owner["reason"].strip()
                or not _tested_change(attempt, owner["version"])
            ):
                raise ValueError(
                    "An owner decision needs a tested change, decision and reason."
                )
        deployment = row["deployment"]
        if deployment is not None and not _tested_change(
            attempt, deployment["version"]
        ):
            raise ValueError("The deployment does not match a tested change.")
        if lesson := (row["approved_lesson"] or "").strip():
            sources[f"Lesson {len(sources) + 1} ({path.name})"] = lesson
        sources[f"Attempt ({path.name})"] = json.dumps(attempt, ensure_ascii=False)
        for field, label in (
            ("owner_decision", "Owner decision"),
            ("deployment", "Deployment"),
            ("customer_outcome", "Customer outcome"),
        ):
            if row[field] is not None:
                sources[f"{label} ({path.name})"] = json.dumps(
                    row[field], ensure_ascii=False
                )
    return sources


def record_deployment(file, *, version, reference):
    """Record an external receipt without granting approval or deploying anything."""
    path = file.with_suffix(".json")
    history = json.loads(path.read_text(encoding="utf-8"))
    matches = [
        row for row in history.values() if _tested_change(row["attempt"], version)
    ]
    if len(matches) != 1 or not reference.strip():
        raise ValueError(
            "Supply a unique tested change and an external deployment reference."
        )
    (row,) = matches
    if row["deployment"] is not None:
        raise ValueError("A deployment is already recorded.")
    row["deployment"] = {"version": version, "reference": reference.strip()}
    path.write_text(
        json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
