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


def check_rubric_grades(
    test_case: dict, grading: dict, *, expects_rubric: bool
) -> None:
    """Some exports represent grader errors as failed assertions."""
    # The saved examples use flat assertions. Component results follow assertion order.
    checks = test_case.get("assert") or []
    grades = grading.get("componentResults") or []
    if not grades and len(checks) <= 1:
        grades = [grading]
    rubric_indices = {
        i
        for i, check in enumerate(checks)
        if isinstance(check, dict) and check.get("type") == "llm-rubric"
    }
    for i, grade in enumerate(grades):
        if not isinstance(grade, dict):
            raise ValueError("Expected a grading component for each assertion.")
        if (grade.get("assertion") or {}).get("type") == "llm-rubric":
            rubric_indices.add(i)
    if checks and (rubric_indices or expects_rubric) and len(grades) != len(checks):
        raise ValueError(
            "Cannot confirm a completed rubric grade from partial results."
        )
    if expects_rubric and not rubric_indices:
        # The legacy format appends its rubric last, even if the export omits assertions.
        rubric_indices.add(len(grades) - 1)

    for i in sorted(rubric_indices):
        grade = grades[i] if i < len(grades) else {}
        prompt = (grade.get("metadata") or {}).get("renderedGradingPrompt")
        if (
            not isinstance(grade.get("pass"), bool)
            or not isinstance(prompt, str)
            or not prompt.strip()
        ):
            raise ValueError(
                f"Cannot confirm a completed rubric grade for assertion {i + 1}."
            )


def promptfoo_summary(
    path: Path, suite: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Check the result structure and, when supplied, the full eval-to-trace mapping."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return summarize(data, suite)


def summarize(data: dict, suite: list[dict] | None = None) -> dict:
    expected = {}
    if suite is not None:
        expected = {item["eval_id"]: item for item in prepare_suite(suite)}

    report = data.get("results")
    if not isinstance(report, dict):
        raise ValueError("Missing Promptfoo results.")
    if report.get("outputs") and report.get("results"):
        raise ValueError("Conflicting Promptfoo result lists.")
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
        if reason_code in (2, "2") or (
            result.get("error") and reason_code not in (1, "1")
        ):
            raise ValueError(
                "Promptfoo reported an execution error. Check the run before grading."
            )
        test_case = result.get("testCase") or {}
        test_vars = test_case.get("vars") or {}
        key = eval_id((test_case.get("metadata") or {}).get("eval_id"))
        trace = test_vars.get("trace_id")
        if not isinstance(trace, str) or not trace.strip():
            raise ValueError("Each result needs an eval ID and a trace ID.")
        if key in seen:
            raise ValueError("Duplicate eval ID in results.")
        if expected and expected.get(key, {}).get("source_trace_id") != trace:
            raise ValueError("Unexpected eval ID or trace ID.")
        seen.add(key)
        grading = result.get("gradingResult") or {}
        components = grading.get("componentResults") or []
        check_rubric_grades(
            test_case, grading, expects_rubric="rubric" in expected.get(key, {})
        )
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
        rows.append(
            {
                "eval_id": key,
                "title": test_case.get("description") or "Untitled",
                "trace_id": trace,
                "trace_label": test_vars.get("trace_label"),
                "passed": result["success"],
                "score": result.get("score"),
                "explanation": reason,
            }
        )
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
    parser.add_argument(
        "report", type=Path, nargs="?", default=Path(__file__).with_name("demo.json")
    )
    args = parser.parse_args()
    try:
        summary = promptfoo_summary(args.report)
    except (OSError, ValueError, TypeError, AttributeError):
        parser.error("Check the report path, trace IDs and completed grades.")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
