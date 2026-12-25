"""Report evidence for the ten sample principles. Never execute catalog data."""

import argparse
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_models import DATES
from sample_catalog import ROOT, load_catalog


def evidence(sample, today):
    due = sample["review_by"]
    lifecycle = "missing"
    if due:
        lifecycle = "overdue" if date.fromisoformat(due) < today else "recorded"

    def recorded(*fields):
        return (
            "recorded" if all(sample[key] is not None for key in fields) else "missing"
        )

    return {
        "Owner": recorded("owner"),
        "Models and tests": recorded("models", "tests"),
        "Guide": recorded("guide"),
        "Single source": recorded("source"),
        "Reproducibility": recorded("dependencies"),
        "Safe defaults": "manual",
        "Simplicity": "manual",
        "Public access": "manual",
        "Lifecycle": lifecycle,
        "Language coverage": "manual",
    }


def workflow_paths(root=ROOT):
    """Read the path filters of workflows that run sample tests."""
    workflows = root / ".github/workflows"
    paths = set()
    for path in [
        workflows / "test-examples.yml",
        workflows / "validate-usage-budget.yml",
        *workflows.glob("validate-*-translation.yml"),
    ]:
        if path.is_symlink():
            raise ValueError("Expected a regular sample workflow")
        workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        patterns = workflow["on"]["pull_request"]["paths"]
        if any(pattern.startswith("!") for pattern in patterns):
            raise ValueError(
                f"Review exclusions in {path.name} before reporting CI coverage"
            )
        paths.update(patterns)
    return paths


def missing_triggers(sample, paths):
    """Check exact files and recursive directory filters used by sample CI."""
    directories = tuple(p[:-2] for p in paths if p.endswith("/**"))
    files = {
        sample["entry"],
        sample["source"],
        *(sample["tests"] or []),
        *(sample["dependencies"] or []),
    }
    return sorted(
        p for p in files if p and p not in paths and not p.startswith(directories)
    )


def unlisted_manifests(samples, files):
    recorded = {path for sample in samples for path in sample["dependencies"] or []}
    return sorted(
        name
        for name in files
        if name not in recorded
        and (
            Path(name).name in {"package.json", "pyproject.toml"}
            or Path(name).match("requirements*.txt")
        )
    )


def report(samples, today, *, paths=None, shutdowns=None):
    rows = []
    for item in samples:
        due = item["review_by"]
        rows.append(
            {
                "entry": item["entry"],
                "stage": item["stage"],
                "owner": item["owner"],
                "review_by": due,
                "review_due_soon": bool(
                    due
                    and today <= date.fromisoformat(due) <= today + timedelta(days=30)
                ),
                "missing_fields": sorted(k for k, v in item.items() if v is None),
                "missing_ci_paths": missing_triggers(item, paths)
                if paths is not None
                else None,
                "model_shutdowns": {
                    model: shutdowns[model.lower()]
                    for model in item["models"] or []
                    if shutdowns and model.lower() in shutdowns
                },
                "evidence": evidence(item, today),
            }
        )
    return rows


def markdown(rows, today, manifests=()):
    print(f"## Sample evidence on {today} UTC\n")
    print(
        f"{len(rows)} samples. Recorded means a field is present, not that a principle passed."
    )
    print(
        "CI filters show which paths trigger a workflow. Check the test commands and results separately."
    )
    print("Confirm model availability, guide fit, code reuse and clean setup.")
    print("Use the four manual checks in the review checklist for every sample.\n")
    print("| Principle | Recorded | Missing | Overdue | Manual |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for key in rows[0]["evidence"]:
        values = [row["evidence"][key] for row in rows]
        counts = [
            str(values.count(x)) for x in ("recorded", "missing", "overdue", "manual")
        ]
        print(f"| {key} | " + " | ".join(counts) + " |")

    print("\n| Sample | Stage | Owner | Review by | Follow-up |")
    print("| --- | --- | --- | --- | --- |")
    for row in rows:
        gaps = []
        if row["missing_fields"]:
            gaps.append("Missing " + ", ".join(row["missing_fields"]))
        if row["evidence"]["Lifecycle"] == "overdue":
            gaps.append("Lifecycle (overdue)")
        elif row["review_due_soon"]:
            gaps.append("Review within 30 days")
        if row["missing_ci_paths"]:
            names = ", ".join(f"`{p}`" for p in row["missing_ci_paths"])
            gaps.append("Check CI filters for " + names)
        for model, day in row["model_shutdowns"].items():
            state = "retired" if date.fromisoformat(day) <= today else "retires"
            gaps.append(f"`{model}` {state} {day}")
        print(
            f"| `{row['entry']}` | {row['stage']} | `{row['owner'] or '—'}` | "
            f"{row['review_by'] or '—'} | {' · '.join(gaps) or 'None'} |"
        )

    if manifests:
        print("\n### Check whether these manifests belong in the catalog\n")
        for name in manifests:
            # Git paths outside the schema can contain Markdown or newlines.
            safe = json.dumps(name).replace("`", r"\u0060")
            print(f"- `{safe}`")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="Emit per-sample evidence as JSON"
    )
    args = parser.parse_args()
    today = datetime.now(UTC).date()
    samples = load_catalog()
    shutdowns = json.loads(DATES.read_text(encoding="utf-8"))
    rows = report(samples, today, paths=workflow_paths(), shutdowns=shutdowns)
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", "examples"], cwd=ROOT
    )
    manifests = unlisted_manifests(
        samples, tracked.decode("utf-8", "surrogateescape").split("\0")
    )
    if args.json:
        print(
            json.dumps(
                {
                    "as_of_utc": today.isoformat(),
                    "samples": rows,
                    "unlisted_manifests": manifests,
                },
                indent=2,
            )
        )
    else:
        markdown(rows, today, manifests)
