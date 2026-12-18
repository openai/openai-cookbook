"""Summarize one saved single-provider Promptfoo run without making requests."""

import argparse
import json
from pathlib import Path
from typing import Any


def eval_id(value: Any) -> str:
    """Treat an integer ID and its string representation as the same ID."""
    if type(value) not in (str, int) or not str(value).strip():
        raise ValueError("Expected an eval ID as a nonempty string or integer.")
    return str(value).strip()


def prepare_suite(suite: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate the mapping before running any paid grading."""
    if not suite:
        raise ValueError("Expected at least one eval.")
    normalized = []
    seen = set()
    for item in suite:
        key = eval_id(item.get("eval_id"))
        if key in seen:
            raise ValueError("Duplicate eval ID in suite.")
        seen.add(key)
        trace = item.get("source_trace_id")
        if not isinstance(trace, str) or not trace.strip():
            raise ValueError("Expected a nonempty trace ID.")
        normalized.append(dict(item, eval_id=key))
    return normalized


def promptfoo_summary(
    path: Path, suite: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Check the result structure and, when supplied, the full eval-to-trace mapping."""
    expected = {}
    if suite is not None:
        expected = {item["eval_id"]: item["source_trace_id"] for item in prepare_suite(suite)}

    data = json.loads(path.read_text(encoding="utf-8"))
    report = data.get("results")
    if not isinstance(report, dict):
        raise ValueError("Missing Promptfoo results.")
    results = report.get("outputs") or report.get("results")
    if not isinstance(results, list) or not results:
        raise ValueError("Expected a nonempty list of Promptfoo results.")
    seen = set()
    rows = []
    for result in results:
        if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
            raise ValueError("Each result needs a boolean success flag.")
        # Promptfoo distinguishes a failed assertion (1) from a runner error (2).
        reason_code = result.get("failureReason")
        if reason_code in (2, "2") or (result.get("error") and reason_code not in (1, "1")):
            raise ValueError("Promptfoo reported an execution error. Check the run before grading.")
        test_case = result.get("testCase") or {}
        test_vars = test_case.get("vars") or {}
        key = eval_id((test_case.get("metadata") or {}).get("eval_id"))
        trace = test_vars.get("trace_id")
        if not isinstance(trace, str) or not trace.strip():
            raise ValueError("Each result needs an eval ID and a trace ID.")
        if key in seen:
            raise ValueError("Duplicate eval ID in results.")
        if expected and expected.get(key) != trace:
            raise ValueError("Unexpected eval ID or trace ID.")
        seen.add(key)
        grading = result.get("gradingResult") or {}
        components = grading.get("componentResults") or []
        # In Promptfoo 0.121.9, grader outages can look like assertion failures.
        # Only a completed local rubric grade carries the rendered grading prompt.
        has_rubric = any(
            check.get("type") == "llm-rubric"
            for check in test_case.get("assert") or []
            if isinstance(check, dict)
        )
        if has_rubric and not result["success"] and not any(
            (grade.get("metadata") or {}).get("renderedGradingPrompt")
            for grade in components or [grading]
            if isinstance(grade, dict)
        ):
            raise ValueError("Cannot confirm a completed rubric grade. Check the grader output.")
        failing_component = next(
            (
                component
                for component in components
                if isinstance(component, dict) and component.get("pass") is False
            ),
            None,
        )
        reason = str(grading.get("reason") or "")
        if not reason and failing_component:
            reason = str(failing_component.get("reason") or "")
        if not reason and components and isinstance(components[0], dict):
            reason = str(components[0].get("reason") or "")
        rows.append({
            "eval_id": key,
            "title": test_case.get("description") or "Untitled",
            "trace_id": trace,
            "trace_label": test_vars.get("trace_label"),
            "passed": result["success"],
            "score": result.get("score"),
            "explanation": reason,
        })
    if expected and seen != set(expected):
        raise ValueError("Promptfoo omitted one or more expected evals.")
    return {
        "backend": "promptfoo",
        "total": len(rows),
        "passed": sum(row["passed"] for row in rows),
        "failed": sum(not row["passed"] for row in rows),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=Path(__file__).with_name("demo.json"))
    args = parser.parse_args()
    try:
        summary = promptfoo_summary(args.report)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
