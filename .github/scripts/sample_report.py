"""Report evidence for the ten sample principles. Never execute catalog data."""

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sample_catalog import load_catalog


def evidence(sample, today):
    due = sample["review_by"]
    lifecycle = "missing"
    if due:
        lifecycle = "overdue" if date.fromisoformat(due) < today else "recorded"

    def recorded(*fields):
        return "recorded" if all(sample[key] is not None for key in fields) else "missing"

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


def report(samples, today):
    return [
        {"entry": item["entry"], "stage": item["stage"], "evidence": evidence(item, today)}
        for item in samples
    ]


def markdown(rows, today):
    print(f"## Sample evidence on {today} UTC\n")
    print(f"{len(rows)} samples. Recorded means a field is present, not that a principle passed.")
    print("Check model availability, test results, guide fit, code reuse and clean setup separately.")
    print("Use the four manual checks in the review checklist for every sample.\n")
    print("| Principle | Recorded | Missing | Overdue | Manual |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for key in rows[0]["evidence"]:
        values = [row["evidence"][key] for row in rows]
        counts = [str(values.count(x)) for x in ("recorded", "missing", "overdue", "manual")]
        print(f"| {key} | " + " | ".join(counts) + " |")

    print("\n| Sample | Stage | Missing or overdue evidence |")
    print("| --- | --- | --- |")
    for row in rows:
        gaps = [f"{k} ({v})" for k, v in row["evidence"].items() if v in ("missing", "overdue")]
        print(f"| `{row['entry']}` | {row['stage']} | {', '.join(gaps) or 'None'} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit per-sample evidence as JSON")
    args = parser.parse_args()
    today = datetime.now(timezone.utc).date()
    rows = report(load_catalog(), today)
    if args.json:
        print(json.dumps({"as_of_utc": today.isoformat(), "samples": rows}, indent=2))
    else:
        markdown(rows, today)
