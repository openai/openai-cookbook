from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any


def summarize_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "total_examples": len(results),
    }
    score_keys = sorted(
        {key for item in results for key in item.get("scores", {}).keys()}
    )

    for key in score_keys:
        values = [
            item["scores"][key] for item in results if key in item.get("scores", {})
        ]
        bool_values = [value for value in values if isinstance(value, bool)]
        numeric_values = [
            value
            for value in values
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        ]
        string_values = [value for value in values if isinstance(value, str)]

        if bool_values:
            summary[f"{key}_pass_rate"] = sum(bool_values) / len(bool_values)
        if numeric_values:
            summary[f"{key}_avg"] = sum(numeric_values) / len(numeric_values)
        if string_values:
            summary[f"{key}_counts"] = dict(Counter(string_values))

    return summary


def save_results(run_dir: Path, results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        raise ValueError("No images were graded.")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    with (run_dir / "results.csv").open("w", newline="", encoding="utf-8") as csv_file:
        fields = list(dict.fromkeys(key for row in results for key in row))
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()
        for row in results:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (dict, list))
                    else value
                    for key, value in row.items()
                }
            )

    summary = summarize_results(results)
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return summary
