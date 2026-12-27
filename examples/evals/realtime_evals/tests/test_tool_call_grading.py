"""Offline regression tests for deterministic Realtime tool-call scores."""

import json
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.graders import (
    check_tool_args_correct,
    check_tool_call_names_correct,
    compute_tool_call_grade,
    expected_args_subset,
    run_default_grader,
)
from shared.realtime_utils import ToolCallAccumulator
from shared.result_types import ToolCallRecord


@pytest.mark.parametrize("key", ["value", "order_id", "new_address"])
@pytest.mark.parametrize(
    "left,right,match",
    [
        (None, None, True),
        (None, "None", False),
        ("", [], False),
        ("", {}, False),
        ([], {}, False),
        ("A123", ["A123"], False),
        ("{'id': 'x'}", {"id": "x"}, False),
        (False, 0, False),
        (True, "true", False),
        (True, True, True),
        (1, [1], False),
        (1, "[1]", False),
        (42, "42", True),
        (42, "4-2", False),
        (42, "042", False),
        (0, "1e-400", False),
        (0, "-0.0", True),
        (10, "1_0", False),
        (-2, "2", False),
        (1.25, "1 25", False),
        (1e-5, "1e+05", False),
        (1e-5, "0.00001", True),
        (1000, "1e3", True),
        (9007199254740993, "9007199254740993.0", True),
        (9007199254740993, "9007199254740992.0", False),
    ],
)
def test_json_values_in_both_directions(key, left, right, match):
    for expected, actual in [(left, right), (right, left)]:
        assert expected_args_subset({key: expected}, {key: actual}) is match
        args = {"items": [{key: expected}]}
        call = {"name": "lookup", "arguments": {"items": [{key: actual}]}}
        passed, reason = check_tool_args_correct([call], "lookup", args)
        assert passed is match
        assert bool(reason) is not match


@pytest.mark.parametrize("key", ["value", "order_id", "new_address"])
def test_only_extra_keys_and_trailing_items_are_optional(key):
    expected = {key: [{"x": None}, 2]}
    assert expected_args_subset(expected, {key: [{"x": None, "extra": 3}, 2, 4]})
    for items in [[{}, 2], [{"x": "None"}, 2], [{"x": None}], [2, {"x": None}]]:
        assert not expected_args_subset(expected, {key: items})


def test_special_normalization_only_applies_to_string_pairs():
    assert expected_args_subset({"order_id": "12-34"}, {"order_id": "1234"})
    assert not expected_args_subset({"order_id": "12-34"}, {"order_id": 1234})
    assert not expected_args_subset({"order_id": 1234}, {"order_id": "12 34"})
    assert expected_args_subset(
        {"customer": {"new_address": "12 Pine St, WA"}},
        {"customer": {"new_address": "12 Pine Street Washington"}},
    )


def test_deep_arguments_do_not_use_the_python_call_stack():
    nested = "[" * 600 + "1" + "]" * 600
    expected = '{"order_id":' + nested + "}"
    call = ToolCallRecord("lookup", {"order_id": json.loads(nested)})
    assert (
        compute_tool_call_grade("lookup", expected, [call])["tool_call_arg_correctness"]
        == 1
    )
    call.arguments["order_id"] = [call.arguments["order_id"]]
    assert not check_tool_args_correct([call], "lookup", json.loads(expected))[0]


@pytest.mark.parametrize(
    "invalid",
    [
        "null",
        "[]",
        "true",
        "broken",
        '{"x":NaN}',
        pytest.param("[" * 2000, id="too-deep"),
    ],
)
def test_invalid_arguments_cannot_earn_credit_as_an_empty_object(invalid):
    valid_call = ToolCallRecord("lookup", {"id": "x"})
    invalid_call = ToolCallRecord("lookup", raw_arguments=invalid)
    for text, call, prediction in [
        (invalid, valid_call, {"id": "x"}),
        ("{}", invalid_call, {}),
    ]:
        grade = compute_tool_call_grade("lookup", text, [call])
        assert grade["tool_call_correctness"] == 1
        assert grade["tool_call_arg_correctness"] == 0
        assert json.loads(grade["pred_tool_call_arg"]) == prediction


@pytest.mark.parametrize(
    "arguments", [None, [], {"n": float("inf")}, {"n": float("nan")}]
)
def test_invalid_decoded_arguments_fail_even_with_no_required_keys(arguments):
    call = {"name": "lookup", "arguments": arguments}
    assert not check_tool_args_correct([call], "lookup", {})[0]


def test_blank_expectations_and_absent_calls():
    call = ToolCallRecord("lookup", {"id": 1})
    assert (
        compute_tool_call_grade("lookup", "", [call])["tool_call_arg_correctness"] == 1
    )
    for name, calls, score, prediction in [
        ("", [], 1, ""),
        ("lookup", [], 0, "{}"),
        ("", [call], 0, '{"id": 1}'),
        ("other", [call], 0, '{"id": 1}'),
    ]:
        assert compute_tool_call_grade(name, "", calls) == {
            "tool_call_correctness": score,
            "tool_call_arg_correctness": score,
            "pred_tool_call": "lookup" if calls else "",
            "pred_tool_call_arg": prediction,
        }


def test_retries_report_the_first_match_and_count_every_call():
    accumulator = ToolCallAccumulator()
    values = ["9007199254740992.0", "9007199254740993.0", "9007199254740993"]
    output = [
        {
            "type": "function_call",
            "name": "lookup",
            "call_id": str(i),
            "arguments": '{"id":' + value + ',"attempt":' + str(i) + "}",
        }
        for i, value in enumerate(values)
    ]
    accumulator.handle_event_payload(
        {"type": "response.done", "response": {"output": output}}
    )
    calls = [
        ToolCallRecord.from_mapping(call) for call in accumulator.build_tool_calls()
    ]
    expected = {"id": 9007199254740993}
    assert not check_tool_args_correct(calls[:1], "lookup", expected)[0]
    assert run_default_grader(
        "tool_call_args",
        tool_calls=calls,
        expected_tool_name="lookup",
        expected_args=expected,
    ) == (True, "")
    result = compute_tool_call_grade("lookup", json.dumps(expected), calls)
    assert result["tool_call_correctness"] == 0
    assert result["tool_call_arg_correctness"] == 1
    assert result["pred_tool_call_arg"] == output[1]["arguments"]


def test_name_counts_ignore_order_and_mismatches_report_the_first_named_call():
    calls = [
        ToolCallRecord("other"),
        ToolCallRecord("lookup", {"id": 1}),
        ToolCallRecord("lookup", {"id": 2}),
    ]
    assert check_tool_call_names_correct(calls, ["lookup", "other", "lookup"])[0]
    assert not check_tool_call_names_correct(calls, ["lookup", "other"])[0]
    expected = ["other", "lookup", "lookup"]
    assert not check_tool_call_names_correct(calls[:2], expected)[0]
    result = compute_tool_call_grade("lookup", '{"id": 3}', calls)
    assert result["tool_call_arg_correctness"] == 0
    assert result["pred_tool_call"] == "lookup"
    assert json.loads(result["pred_tool_call_arg"]) == {"id": 1}
