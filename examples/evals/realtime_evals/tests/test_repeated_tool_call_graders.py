import csv
import io
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.graders import (
    check_tool_args_correct,
    check_tool_call_names_correct,
    compute_tool_call_grade,
)
from shared.result_types import CrawlEvalResult


def test_tool_name_grader_preserves_duplicate_call_count() -> None:
    passed, _ = check_tool_call_names_correct(
        [{"name": "lookup_order"}],
        ["lookup_order", "lookup_order"],
    )

    assert passed is False


def test_tool_name_grader_remains_order_insensitive() -> None:
    passed, reason = check_tool_call_names_correct(
        [
            {"name": "lookup_order"},
            {"name": "send_email"},
            {"name": "lookup_order"},
        ],
        ["send_email", "lookup_order", "lookup_order"],
    )

    assert passed is True
    assert reason == ""


def test_tool_args_grader_checks_later_calls_with_same_name() -> None:
    passed, reason = check_tool_args_correct(
        [
            {"name": "lookup_order", "arguments": {"order_id": "ORD-WRONG"}},
            {"name": "lookup_order", "arguments": {"order_id": "ORD-1001"}},
        ],
        "lookup_order",
        {"order_id": "ORD-1001"},
    )

    assert passed is True
    assert reason == ""


def test_compatibility_grade_reports_matching_repeated_call_arguments() -> None:
    result = compute_tool_call_grade(
        "lookup_order",
        '{"order_id":"ORD-1001"}',
        [
            {"name": "lookup_order", "arguments": {"order_id": "ORD-WRONG"}},
            {"name": "lookup_order", "arguments": {"order_id": "ORD-1001"}},
        ],
    )

    assert result["tool_call_correctness"] == 0
    assert result["tool_call_arg_correctness"] == 1
    assert json.loads(result["pred_tool_call_arg"]) == {"order_id": "ORD-1001"}


def test_repeated_calls_from_saved_result_use_first_matching_arguments() -> None:
    calls = [
        {"name": "lookup_order", "arguments": {"order_id": order, "attempt": attempt}}
        for attempt, order in enumerate(["WRONG", "ORD-1001", "ORD-1001"], start=1)
    ]
    row = {
        "input_audio_path": "input.wav",
        "event_log_path": "events.jsonl",
        "gt_tool_call": "lookup_order",
        "gt_tool_call_arg": '{"order_id":"ORD-1001"}',
        "tool_calls": json.dumps(calls),
    }
    saved = io.StringIO()
    writer = csv.DictWriter(saved, fieldnames=list(row))
    writer.writeheader()
    writer.writerow(row)
    saved.seek(0)
    restored = CrawlEvalResult.from_csv_row(next(csv.DictReader(saved)))
    expected = restored.expected_tool_call

    assert check_tool_call_names_correct(restored.tool_calls, [expected.name] * 3)[0]
    assert not check_tool_call_names_correct(restored.tool_calls, [expected.name] * 2)[
        0
    ]
    grade = compute_tool_call_grade(
        expected.name, expected.arguments_json, restored.tool_calls
    )
    assert grade["tool_call_correctness"] == 0
    assert grade["tool_call_arg_correctness"] == 1
    assert json.loads(grade["pred_tool_call_arg"]) == calls[1]["arguments"]
