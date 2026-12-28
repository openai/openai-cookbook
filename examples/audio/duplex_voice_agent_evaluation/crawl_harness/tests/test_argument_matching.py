"""Test JSON type handling and text normalization in tool argument grading."""

from typing import Any

import pytest

from shared.grading.matching import expected_arguments_match, normalize_argument_text
from shared.grading.scoring import build_result
from shared.observability.timeline import AgentEvent, Timeline
from shared.scenarios import Scenario


@pytest.mark.parametrize(
    ("wanted", "observed"),
    [(None, "None"), (2, [2]), ("Maya", ["Maya"]), ("", []), ("", {}), ("{'name': 'Maya'}", {"name": "Maya"})],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_mismatched_json_types_do_not_match(wanted: Any, observed: Any, reverse: bool) -> None:
    if reverse:
        wanted, observed = observed, wanted
    assert not expected_arguments_match({"value": wanted}, {"value": observed})
    assert not expected_arguments_match({"nested": {"value": wanted}}, {"nested": {"value": observed}})
    assert not expected_arguments_match({"items": [wanted]}, {"items": [observed]})


@pytest.mark.parametrize(
    ("wanted", "observed"),
    [
        (None, None),
        (-2, " -2 "),
        ("2", 2),
        (-1.5, "-1.5"),
        ("Maya Smith!", "maya smith"),
        ("window-seat", "Window seat"),
        (2, 2.0),
        (2, "2"),
        (True, True),
        ({}, {"extra": 1}),
        ([], ["extra"]),
        ({"name": "Maya"}, {"name": "maya", "extra": 1}),
        ([None, {"name": "Maya"}], [None, {"name": "maya", "extra": 1}, "suffix"]),
    ],
)
def test_existing_matching_rules_are_preserved(wanted: Any, observed: Any) -> None:
    assert expected_arguments_match({"value": wanted}, {"value": observed})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("కారు, दिन!", "కారు दिन"),
        ("  Straße_1...\tCAFE\u0301!", "strasse_1 café"),
        ("α\u0345\u0301", "άι"),  # Reorder the accent before folding the Greek iota subscript.
        ("q\u0323\u0301", "q\u0323\u0301"),
        ("a\u20dd", "a\u20dd"),
        ("Gate✈\ufe0e12", "gate 12"),
        ("Gate✈\ufe0f12", "gate 12"),
    ],
)
def test_normalization_keeps_marks_attached_to_words(text: str, expected: str) -> None:
    assert normalize_argument_text(text) == expected


def test_missing_keys_and_boolean_number_mismatches_remain_rejected() -> None:
    assert not expected_arguments_match({"value": None}, {})
    assert not expected_arguments_match({"value": True}, {"value": 1})
    assert not expected_arguments_match({"value": 1}, {"value": True})


@pytest.mark.parametrize(("wanted", "observed"), [([1, 2], [1]), ([1, 2], [2, 1]), (2, 3)])
def test_short_or_reordered_lists_and_unequal_numbers_do_not_match(wanted: Any, observed: Any) -> None:
    assert not expected_arguments_match({"value": wanted}, {"value": observed})


@pytest.mark.parametrize(
    ("number", "text"),
    [(2, "-2"), (-2, "2"), (1.5, "-1.5"), (1.5, "1 5"), (1e-10, "1e+10"), (2, "[2]")],
)
def test_numeric_text_preserves_sign_and_decimal_point(number: int | float, text: str) -> None:
    assert not expected_arguments_match({"value": number}, {"value": text})
    assert not expected_arguments_match({"value": text}, {"value": number})


@pytest.mark.parametrize(
    ("wanted", "observed", "satisfied"),
    [
        (None, None, True),
        (None, "None", False),
        ("కారు", "కూర", False),
        ("दिन", "दीन", False),
        ("Café", "CAFE\u0301!", True),
    ],
)
def test_result_grades_required_tool_argument(wanted: str | None, observed: str | None, satisfied: bool) -> None:
    scenario = Scenario.model_validate(
        {
            "id": "set-preference",
            "title": "Update a preference",
            "interaction": "single_turn",
            "input": {"text": "Update my preference."},
            "expected": {
                "answer": "Your preference has been updated.",
                "tools": {"required": [{"name": "set_preference", "arguments": {"preference": wanted}}]},
            },
        }
    )
    timeline = Timeline()
    timeline.agent_events = [
        AgentEvent(
            10,
            "tool.completed",
            "tool",
            name="set_preference",
            status="completed",
            arguments={"preference": observed},
            call_id="preference-1",
        )
    ]
    result = build_result(
        scenario,
        timeline,
        caller_mode="offline_fixture",
        termination_reason="user_stopped",
        turn_metrics=[{"start_ms": 0, "window_end_ms": 100, "action": "STOP"}],
    )
    assert result.task_metrics["matched_tool_call_count"] == int(satisfied)
    assert result.task_metrics["requirements_satisfied"] is satisfied
    assert result.efficiency_metrics["matched_tool_call_count"] == int(satisfied)
    assert result.turn_metrics[0]["task"]["requirements_satisfied"] is satisfied
    assert result.efficiency_metrics["seconds_to_requirements"] == (0.1 if satisfied else None)
