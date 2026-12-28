"""Required tool progress counts distinct invocations, not matching projections."""

from __future__ import annotations

from itertools import permutations

import pytest

from shared.grading.scoring import EvalResult, build_result, unique_tool_invocations
from shared.observability.timeline import Timeline
from shared.scenarios import Scenario
from shared.single_turn.grading import grade_single_turn_example


def _scenario(required_count: int = 2, *, status: str = "completed") -> Scenario:
    return _scenario_with_tools(
        [{"name": "record_action", "arguments": {"value": 2}, "status": status}] * required_count
    )


def _scenario_with_tools(required: list[dict]) -> Scenario:
    return Scenario(
        id="repeated-actions",
        title="Repeated actions",
        interaction="single_turn",
        input={"text": "Record the requested actions."},
        expected={
            "answer": "The requested actions were recorded.",
            "criteria": ["Record every requested action."],
            "tools": {"required": required},
        },
    )


def _turns() -> list[dict]:
    return [
        {"start_ms": 0, "window_end_ms": 100, "action": "OPENING"},
        {"start_ms": 100, "window_end_ms": 200, "action": "SPEAK"},
        {"start_ms": 200, "window_end_ms": 300, "action": "STOP"},
    ]


def _timeline(invocation_count: int) -> Timeline:
    timeline = Timeline()
    for index in range(invocation_count):
        timeline.apply_event(
            {
                "type": "tool.completed",
                "offset_ms": 150 + index * 100,
                "call_id": f"action-{index}",
                "name": "record_action",
                "arguments": {"value": 2},
                "result": {"recorded": True},
            }
        )
    return timeline


@pytest.mark.parametrize("invocation_count", [0, 1, 2])
def test_required_tool_progress_counts_each_distinct_invocation_once(invocation_count: int) -> None:
    result = build_result(
        _scenario(),
        _timeline(invocation_count),
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    assert result.task_metrics["tool_call_coverage"] == invocation_count / 2
    assert result.task_metrics["matched_tool_call_count"] == invocation_count
    assert result.efficiency_metrics["matched_tool_call_count"] == invocation_count
    assert result.task_metrics["requirements_satisfied"] is (invocation_count == 2)
    assert result.task_metrics["task_completed"] is (invocation_count == 2)
    assert len(result.criteria[0]["evidence"]["missing_tool_calls"]) == 2 - invocation_count
    tasks = [turn["task"] for turn in result.turn_metrics]
    assert [task["tool_call_coverage"] for task in tasks] == [0.0, min(invocation_count, 1) / 2, invocation_count / 2]
    assert [task["requirements_satisfied"] for task in tasks] == [False, False, invocation_count == 2]
    assert [len(task["new_matched_tool_calls"]) for task in tasks] == [
        0,
        min(invocation_count, 1),
        invocation_count // 2,
    ]
    assert result.efficiency_metrics["seconds_to_requirements"] == (0.3 if invocation_count == 2 else None)


def test_duplicate_terminal_projections_do_not_satisfy_repeated_requirements() -> None:
    timeline = _timeline(1)
    timeline.apply_event(
        {
            "type": "tool.completed",
            "offset_ms": 250,
            "call_id": "action-0",
            "name": "record_action",
            "arguments": {"value": 2},
            "result": {"recorded": True},
        }
    )
    result = build_result(
        _scenario(),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    assert result.task_metrics["tool_call_coverage"] == 0.5
    assert result.task_metrics["requirements_satisfied"] is False
    assert result.efficiency_metrics["unique_tool_invocation_count"] == 1
    assert result.efficiency_metrics["seconds_to_requirements"] is None
    tasks = [turn["task"] for turn in result.turn_metrics]
    assert [task["tool_call_coverage"] for task in tasks] == [0.0, 0.5, 0.5]
    assert [len(task["new_matched_tool_calls"]) for task in tasks] == [0, 1, 0]
    assert [len(task["tool_calls"]) for task in tasks] == [0, 1, 1]


def _generated_action(offset_ms: int) -> dict:
    return {
        "type": "response.output_item.done",
        "offset_ms": offset_ms,
        "item": {
            "type": "function_call",
            "name": "record_action",
            "call_id": "action-0",
            "status": "completed",
            "arguments": '{"value":2}',
        },
    }


@pytest.mark.parametrize("execution_first", [False, True])
@pytest.mark.parametrize("output", [{"recorded": True}, [], {}, "", False, 0])
def test_split_result_keeps_execution_time_and_matches_once(execution_first: bool, output: object) -> None:
    execution = {
        "type": "tool.completed",
        "offset_ms": 50 if execution_first else 150,
        "name": "record_action",
        "call_id": "action-0",
        "result": output,
    }
    generated = _generated_action(150 if execution_first else 50)
    events = [execution, generated] if execution_first else [generated, execution]
    timeline = _timeline_from_events(events)
    original = timeline.agent_events.copy()

    result = build_result(
        _scenario(required_count=1),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    (invocation,) = unique_tool_invocations(timeline.agent_events)
    assert invocation.event_type == "tool.completed"
    assert invocation.timestamp_ms == execution["offset_ms"]
    assert invocation.arguments == {"value": 2}
    assert invocation.result == output
    assert timeline.agent_events == original
    assert result.efficiency_metrics["tool_event_count"] == 2
    assert result.efficiency_metrics["unique_tool_invocation_count"] == 1
    assert result.task_metrics["matched_tool_call_count"] == 1
    assert result.efficiency_metrics["matched_tool_call_count"] == 1
    assert result.efficiency_metrics["unexpected_completed_tool_invocation_count"] == 0
    assert result.turn_metrics[0]["task"]["tool_call_coverage"] == (0.0 if execution_first else 1.0)


@pytest.mark.parametrize("arguments", [{}, {"value": 3}])
@pytest.mark.parametrize("order", list(permutations(range(3))))
def test_execution_arguments_override_generated_arguments(arguments: dict, order: tuple[int, ...]) -> None:
    partial = {
        "type": "tool.completed",
        "offset_ms": 150,
        "name": "record_action",
        "call_id": "action-0",
        "result": {"recorded": True},
    }
    complete = {**partial, "offset_ms": 250, "arguments": arguments}
    projections = [_generated_action(50), partial, complete]
    timeline = _timeline_from_events([projections[index] for index in order])
    (invocation,) = unique_tool_invocations(timeline.agent_events)
    assert invocation.arguments == arguments
    assert invocation.result == complete["result"]
    assert invocation.timestamp_ms == complete["offset_ms"]

    result = build_result(
        _scenario(required_count=1),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    assert result.task_metrics["matched_tool_call_count"] == 0
    assert result.task_metrics["requirements_satisfied"] is False
    assert result.turn_metrics[-1]["task"]["requirements_satisfied"] is False
    assert result.efficiency_metrics["seconds_to_requirements"] is None
    assert result.efficiency_metrics["unique_tool_invocation_count"] == 1
    assert result.efficiency_metrics["matched_tool_call_count"] == 0
    assert result.efficiency_metrics["unexpected_completed_tool_invocation_count"] == 1


def test_correct_retry_earns_credit_only_after_conflicting_execution() -> None:
    execution = {"type": "tool.completed", "name": "record_action", "call_id": "action-0"}
    result = _score_events(
        [{"name": "record_action", "arguments": {"value": 2}}],
        [
            _generated_action(50),
            {**execution, "offset_ms": 150, "arguments": {"value": "wrong"}},
            {**execution, "offset_ms": 250, "call_id": "retry", "arguments": {"value": 2}},
        ],
    )

    assert [turn["task"]["requirements_satisfied"] for turn in result.turn_metrics] == [True, False, True]
    assert result.turn_metrics[-1]["task"]["new_matched_tool_calls"] == ["record_action"]
    assert result.efficiency_metrics["seconds_to_requirements"] == 0.3
    assert result.efficiency_metrics["post_requirement_caller_turns"] == 0


@pytest.mark.parametrize(("value", "prohibited"), [(None, True), ("None", False)])
def test_prohibited_call_affects_turn_and_completion_time(value: str | None, prohibited: bool) -> None:
    scenario = Scenario(
        id="keep-preference",
        title="Keep preference",
        interaction="single_turn",
        input={"text": "Keep my preference."},
        expected={
            "answer": "Unchanged.",
            "tools": {"prohibited": [{"name": "set_preference", "arguments": {"value": None}}]},
        },
    )
    timeline = _timeline_from_events(
        [{"type": "tool.completed", "offset_ms": 150, "name": "set_preference", "arguments": {"value": value}}]
    )
    result = build_result(
        scenario,
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )
    assert result.task_metrics["prohibited_tool_call_count"] == int(prohibited)
    assert result.turn_metrics[-1]["task"]["task_completed"] is not prohibited
    assert result.efficiency_metrics["seconds_to_requirements"] == (None if prohibited else 0.1)


def test_failure_keeps_its_error_and_cannot_borrow_completed_arguments() -> None:
    failed = {"type": "tool.failed", "name": "record_action", "call_id": "action-0"}
    timeline = _timeline_from_events(
        [
            _generated_action(50),
            {**failed, "offset_ms": 150, "error": "Timed out"},
            {**failed, "offset_ms": 250, "arguments": {"value": 3}},
        ]
    )

    completed, failure = unique_tool_invocations(timeline.agent_events)
    assert completed.arguments == {"value": 2}
    assert failure.arguments == {"value": 3}
    assert failure.error == "Timed out"
    assert failure.timestamp_ms == 150

    result = build_result(
        _scenario(required_count=1),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )
    assert result.task_metrics["matched_tool_call_count"] == 0
    assert result.turn_metrics[-1]["task"]["requirements_satisfied"] is False
    assert result.efficiency_metrics["seconds_to_requirements"] is None
    assert result.efficiency_metrics["matched_tool_call_count"] == 0
    assert result.efficiency_metrics["unique_completed_tool_invocation_count"] == 0
    assert result.efficiency_metrics["unique_failed_tool_invocation_count"] == 1
    assert result.efficiency_metrics["tool_event_count"] == 3


def test_tool_progress_does_not_use_arguments_from_a_later_projection() -> None:
    timeline = Timeline()
    for timestamp_ms, arguments in [(150, {}), (250, {"value": 2})]:
        timeline.apply_event(
            {
                "type": "tool.completed",
                "offset_ms": timestamp_ms,
                "call_id": "action-0",
                "name": "record_action",
                "arguments": arguments,
            }
        )
    result = build_result(
        _scenario(),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    assert [turn["task"]["tool_call_coverage"] for turn in result.turn_metrics] == [0.0, 0.0, 0.5]
    assert result.task_metrics["tool_call_coverage"] == 0.5
    assert result.efficiency_metrics["seconds_to_requirements"] is None


def test_single_turn_grade_does_not_report_early_completion_for_a_missing_repeat() -> None:
    execution = {"name": "record_action", "arguments": {"value": 2}, "status": "completed"}
    grade = grade_single_turn_example(
        _scenario(),
        [execution],
        _timeline(1),
        interaction_metrics={},
        turn_metrics=_turns(),
        user_audio_ms=0,
        run_name="missing-repeat",
        tts_model="offline",
        offline=True,
        tool_executions=[execution],
    )

    result = grade.source_result
    assert result.task_metrics["matched_tool_call_count"] == 1
    assert result.task_metrics["task_completed"] is False
    assert result.turn_metrics[-1]["task"]["tool_call_coverage"] == 0.5
    assert result.turn_metrics[-1]["task"]["requirements_satisfied"] is False
    assert result.efficiency_metrics["seconds_to_requirements"] is None


def test_single_turn_execution_log_can_revoke_generated_completion() -> None:
    execution = {"name": "record_action", "call_id": "action-0", "arguments": {}, "status": "completed"}
    result = grade_single_turn_example(
        _scenario(required_count=1),
        [execution],
        _timeline_from_events([_generated_action(50)]),
        interaction_metrics={},
        turn_metrics=[{"start_ms": 0, "window_end_ms": 100, "action": "STOP"}],
        user_audio_ms=0,
        run_name="conflicting-execution",
        tts_model="offline",
        offline=True,
        tool_executions=[execution],
    ).source_result

    assert result.task_metrics["requirements_satisfied"] is False
    assert result.turn_metrics[-1]["task"]["requirements_satisfied"] is False
    assert result.turn_metrics[-1]["task"]["task_completed"] is False
    assert result.efficiency_metrics["turns_to_requirements"] is None
    assert result.efficiency_metrics["seconds_to_requirements"] is None
    assert result.efficiency_metrics["post_requirement_caller_turns"] is None
    assert result.efficiency_metrics["post_requirement_substantive_caller_turns"] is None


def test_no_required_tools_preserves_full_coverage() -> None:
    result = build_result(
        _scenario(required_count=0),
        Timeline(),
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    assert result.task_metrics["tool_call_coverage"] == 1.0
    assert result.task_metrics["matched_tool_call_count"] == 0
    assert result.task_metrics["task_completed"] is True
    assert all(turn["task"]["tool_call_coverage"] == 1.0 for turn in result.turn_metrics)
    assert result.efficiency_metrics["seconds_to_requirements"] == 0.1


@pytest.mark.parametrize("status", ["any", "completed"])
def test_called_only_evidence_preserves_required_status_semantics(status: str) -> None:
    timeline = Timeline()
    timeline.apply_event(
        {
            "type": "tool.called",
            "offset_ms": 150,
            "call_id": "action-0",
            "name": "record_action",
            "arguments": {"value": 2},
        }
    )
    result = build_result(
        _scenario(required_count=1, status=status),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    accepted = status == "any"
    assert result.task_metrics["tool_call_coverage"] == float(accepted)
    assert result.task_metrics["requirements_satisfied"] is accepted
    assert [turn["task"]["tool_call_coverage"] for turn in result.turn_metrics] == [
        0.0,
        float(accepted),
        float(accepted),
    ]
    assert result.efficiency_metrics["seconds_to_requirements"] == (0.2 if accepted else None)
    assert result.efficiency_metrics["unique_tool_invocation_count"] == 0


def test_called_and_completed_projections_match_only_one_required_any_call() -> None:
    timeline = Timeline()
    for event_type, timestamp_ms in [("tool.called", 150), ("tool.completed", 250)]:
        timeline.apply_event(
            {
                "type": event_type,
                "offset_ms": timestamp_ms,
                "call_id": "action-0",
                "name": "record_action",
                "arguments": {"value": 2},
            }
        )
    result = build_result(
        _scenario(status="any"),
        timeline,
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )

    assert result.task_metrics["tool_call_coverage"] == 0.5
    assert result.task_metrics["requirements_satisfied"] is False
    assert [turn["task"]["tool_call_coverage"] for turn in result.turn_metrics] == [0.0, 0.5, 0.5]
    assert result.efficiency_metrics["seconds_to_requirements"] is None


def _timeline_from_events(events: list[dict]) -> Timeline:
    timeline = Timeline()
    for event in events:
        timeline.apply_event(event)
    return timeline


def _score_events(required: list[dict], events: list[dict]) -> EvalResult:
    return build_result(
        _scenario_with_tools(required),
        _timeline_from_events(events),
        caller_mode="offline_fixture",
        termination_reason="response_completed",
        turn_metrics=_turns(),
    )


def _search_result(item_id: str, query: str, offset_ms: int) -> dict:
    return {
        "type": "response.output_item.done",
        "offset_ms": offset_ms,
        "item": {
            "type": "web_search_call",
            "id": item_id,
            "status": "completed",
            "action": {"type": "search", "query": query},
        },
    }


def test_distinct_searches_on_the_same_audio_tick_both_count() -> None:
    result = _score_events(
        [{"name": "web_search", "arguments": {"query": query}} for query in ("library", "museum")],
        [_search_result("ws_1", "library", 50), _search_result("ws_2", "museum", 50)],
    )

    assert result.task_metrics["task_completed"]
    assert result.efficiency_metrics["unique_tool_invocation_count"] == 2
    assert result.efficiency_metrics["matched_tool_call_count"] == 2
    assert result.efficiency_metrics["seconds_to_requirements"] == 0.1
    assert result.turn_metrics[0]["task"]["new_matched_tool_calls"] == ["web_search", "web_search"]


def test_search_completion_and_output_item_share_one_invocation_across_turns() -> None:
    result = _score_events(
        [{"name": "web_search"}] * 2,
        [
            {"type": "response.web_search_call.completed", "item_id": "ws_1", "offset_ms": 50},
            _search_result("ws_1", "library", 150),
        ],
    )

    assert result.task_metrics["tool_call_coverage"] == 0.5
    assert result.efficiency_metrics["unique_tool_invocation_count"] == 1
    assert result.efficiency_metrics["seconds_to_requirements"] is None
    assert [turn["task"]["new_matched_tool_calls"] for turn in result.turn_metrics] == [["web_search"], [], []]
    assert [event["item_id"] for event in result.agent_events] == ["ws_1", "ws_1"]


@pytest.mark.parametrize("first_type", ["tool.called", "tool.completed"])
def test_richer_evidence_can_reassign_a_call_without_reporting_it_twice(first_type: str) -> None:
    # A first satisfies only the broad requirement. Once A qualifies for either,
    # the arrival of B must still be able to move A to the specific requirement.
    action = {"name": "record_action", "call_id": "a"}
    result = _score_events(
        [{"name": "record_action", "arguments": {"value": 2}}, {"name": "record_action", "status": "any"}],
        [
            {**action, "type": first_type, "offset_ms": 50},
            {**action, "type": "tool.completed", "arguments": {"value": 2}, "offset_ms": 150},
            {
                "type": "tool.completed",
                "call_id": "b",
                "name": "record_action",
                "arguments": {"value": 3},
                "offset_ms": 250,
            },
        ],
    )

    tasks = [turn["task"] for turn in result.turn_metrics]
    assert [task["tool_call_coverage"] for task in tasks] == [0.5, 0.5, 1.0]
    assert [task["new_matched_tool_calls"] for task in tasks] == [["record_action"], [], ["record_action"]]
    assert result.efficiency_metrics["seconds_to_requirements"] == 0.3
