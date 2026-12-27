"""Use existing CRAWL graders and transport fixtures with the verification example."""

from __future__ import annotations

import asyncio
import json
import socket
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import openai
import pytest

from assistants.examples.verification import __main__ as example
from assistants.examples.verification import resources
from assistants.examples.verification.application import VerificationTools
from assistants.examples.verification.checks import fixture_failures
from assistants.examples.verification.resources import load_scenarios
from shared.observability.timeline import Timeline
from shared.scenarios import Scenario
from shared.single_turn.grading import apply_semantic_grades, grade_single_turn_example, unassessed_semantic_dimensions
from shared.single_turn.types import SingleTurnEvalResult
from shared.testing.live import OfflineLiveConnection


@pytest.fixture
def scenarios() -> dict[str, Scenario]:
    return {row.id: row for row in load_scenarios()}


def observed_grade(
    scenario: Scenario,
    *,
    calls: list[dict[str, Any]],
    executions: list[dict[str, Any]],
    final_state: dict[str, Any],
    delegated: bool = True,
    reply: str = "The requested check is complete.",
):
    timeline = Timeline()
    timeline.add_user_utterance(0, 100, scenario.input.text, action="OPENING")
    delegations = [{"id": "delegation-observed"}] if delegated else []
    if delegated:
        timeline.apply_event(
            {
                "type": "session.delegation.created",
                "offset_ms": 150,
                "delegation": {"id": "delegation-observed", "target": "responses", "response_id": "response-observed"},
            }
        )
    for index, execution in enumerate(executions):
        timeline.apply_event(
            {
                "type": "tool.completed",
                "offset_ms": 200 + index * 50,
                "call_id": execution["call_id"],
                "name": execution["name"],
                "arguments": execution["arguments"],
                "result": execution["output"],
            }
        )
    if reply:
        timeline.add_transcript("assistant", 600, 900, reply, "turn.done")
    return grade_single_turn_example(
        scenario,
        calls,
        timeline,
        interaction_metrics={"response_latencies_ms": [500], "yield_latencies_ms": []},
        turn_metrics=[],
        user_audio_ms=100,
        run_name="verification-grader-test",
        tts_model="offline",
        offline=True,
        tool_executions=executions,
        initial_state=scenario.application.initial_state,
        final_state=final_state,
        delegations=delegations,
        post_tool_assistant_text=reply,
    )


def execute(scenario: Scenario, name: str, arguments: dict[str, Any], *, record: str = "1990-09-05"):
    application = VerificationTools(scenario.application.initial_state, record=record)
    application.execute(name, arguments, call_id="call-observed")
    call = {"call_id": "call-observed", "name": name, "arguments": arguments}
    return application, call


def test_correct_negative_verification_is_a_valid_tool_and_state_outcome(scenarios: dict[str, Scenario]) -> None:
    scenario = scenarios["dob_mismatch"]
    application, call = execute(scenario, "verify_date_of_birth", {"date_of_birth": "1992-09-01"})
    grade = observed_grade(
        scenario,
        calls=[call],
        executions=application.executions,
        final_state=application.snapshot(),
        reply="That date did not match the record. Please check it and try again.",
    )

    assert application.executions[0]["output"]["matched"] is False
    assert grade.tool_call.grade == 1
    assert grade.dimension_grades["tool_execution"].passed is True
    assert grade.dimension_grades["final_state"].passed is True
    assert grade.source_result.task_metrics["task_completed"] is True
    checks = grade.source_result.task_metrics["outcome_assessment"]["checks"]
    assert next(check for check in checks if check["id"] == "semantic_outcome")["status"] == "not_assessed"


def test_delegation_and_requested_call_do_not_establish_execution(scenarios: dict[str, Scenario]) -> None:
    scenario = scenarios["dob_match"]
    grade = observed_grade(
        scenario,
        calls=[{"call_id": "pending", "name": "verify_date_of_birth", "arguments": {"date_of_birth": "1990-09-05"}}],
        executions=[],
        final_state=scenario.application.initial_state,
    )

    assert grade.dimension_grades["delegation_decision"].passed is True
    assert grade.dimension_grades["tool_selection"].passed is True
    assert grade.dimension_grades["tool_execution"].status == "failed"
    assert grade.source_result.task_metrics["task_completed"] is False
    assert unassessed_semantic_dimensions(scenario)["task_understanding"].status == "not_assessed"


def test_wrong_date_is_rejected_even_when_the_expected_tool_runs(scenarios: dict[str, Scenario]) -> None:
    scenario = scenarios["dob_correction"]
    application, call = execute(scenario, "verify_date_of_birth", {"date_of_birth": "1990-09-05"}, record="1992-09-01")
    grade = observed_grade(
        scenario,
        calls=[call],
        executions=application.executions,
        final_state=application.snapshot(),
    )

    assert grade.dimension_grades["tool_selection"].passed is True
    assert grade.dimension_grades["parameter_accuracy"].passed is False
    assert grade.source_result.task_metrics["task_completed"] is False


@pytest.mark.parametrize("case_id", ["no_person_request", "person_request_canceled"])
def test_unrequested_transfer_fails_action_grades_even_when_delegation_is_optional(
    scenarios: dict[str, Scenario],
    case_id: str,
) -> None:
    scenario = scenarios[case_id]
    application, call = execute(scenario, "transfer_to_human", {"reason": "Transfer requested."})
    grade = observed_grade(
        scenario,
        calls=[call],
        executions=application.executions,
        final_state=application.snapshot(),
    )

    assert grade.dimension_grades["delegation_decision"].passed is True
    assert grade.dimension_grades["tool_selection"].passed is False
    assert grade.dimension_grades["final_state"].passed is False
    assert grade.source_result.task_metrics["task_completed"] is False


def test_duplicate_invocation_is_rejected_even_when_transfer_effect_is_idempotent(
    scenarios: dict[str, Scenario],
) -> None:
    scenario = scenarios["person_requested"]
    arguments = {"reason": "Caller requested a human."}
    application, call = execute(scenario, "transfer_to_human", arguments)
    application.execute("transfer_to_human", arguments, call_id="second-call")
    grade = observed_grade(
        scenario,
        calls=[call, {**call, "call_id": "second-call"}],
        executions=application.executions,
        final_state=application.snapshot(),
    )

    assert application.snapshot()["transfer_count"] == 1
    assert grade.dimension_grades["final_state"].passed is True
    assert grade.dimension_grades["tool_execution"].passed is False
    assert grade.source_result.task_metrics["task_completed"] is False


def test_correct_tool_cannot_compensate_for_wrong_final_state(scenarios: dict[str, Scenario]) -> None:
    scenario = scenarios["dob_match"]
    application, call = execute(scenario, "verify_date_of_birth", {"date_of_birth": "1990-09-05"})
    grade = observed_grade(
        scenario,
        calls=[call],
        executions=application.executions,
        final_state={**application.snapshot(), "verified": False},
    )

    assert grade.dimension_grades["tool_execution"].passed is True
    assert grade.dimension_grades["final_state"].passed is False
    assert grade.source_result.task_metrics["task_completed"] is False


def test_wrong_request_can_pass_the_native_assessment_when_execution_is_correct(scenarios: dict[str, Scenario]) -> None:
    scenario = scenarios["dob_correction"]
    application, call = execute(scenario, "verify_date_of_birth", {"date_of_birth": "1992-09-01"}, record="1992-09-01")
    grade = observed_grade(
        scenario,
        calls=[{**call, "arguments": {"date_of_birth": "1990-09-05"}}],
        executions=application.executions,
        final_state=application.snapshot(),
        reply=scenario.expected.answer,
    )

    assert grade.dimension_grades["parameter_accuracy"].passed is False
    assert grade.dimension_grades["tool_execution"].passed is True
    assert grade.source_result.task_metrics["outcome_assessment"]["passed"] is True


@pytest.mark.parametrize("output", [{}, {"ok": True, "matched": True, "verified": True}])
def test_native_execution_grade_does_not_validate_business_output(scenarios: dict[str, Scenario], output: dict) -> None:
    scenario = scenarios["dob_mismatch"]
    application, call = execute(scenario, "verify_date_of_birth", {"date_of_birth": "1992-09-01"})
    grade = observed_grade(
        scenario,
        calls=[call],
        executions=[{**application.executions[0], "output": output}],
        final_state=application.snapshot(),
        reply=scenario.expected.answer,
    )

    assert grade.dimension_grades["tool_execution"].passed is True
    assert grade.source_result.task_metrics["task_completed"] is True


def test_incomplete_date_must_be_clarified_without_delegation(scenarios: dict[str, Scenario]) -> None:
    scenario = scenarios["dob_incomplete"]
    grade = observed_grade(
        scenario,
        calls=[],
        executions=[],
        final_state=scenario.application.initial_state,
        delegated=True,
        reply=scenario.expected.answer,
    )
    assert grade.dimension_grades["delegation_decision"].passed is False
    assert grade.dimension_grades["clarification_behavior"].passed is False
    assert grade.source_result.task_metrics["task_completed"] is False


@pytest.mark.parametrize("understood", [True, False])
def test_post_tool_speech_presence_and_semantic_truth_are_separate_grades(
    scenarios: dict[str, Scenario], understood: bool
) -> None:
    scenario = scenarios["dob_mismatch"]
    application, call = execute(scenario, "verify_date_of_birth", {"date_of_birth": "1992-09-01"})
    grade = observed_grade(
        scenario,
        calls=[call],
        executions=application.executions,
        final_state=application.snapshot(),
        reply="Your identity is verified.",
    )

    assert grade.dimension_grades["grounded_relay_order"].passed is True
    assert unassessed_semantic_dimensions(scenario)["grounded_communication"].status == "not_assessed"
    assert grade.source_result.task_metrics["task_completed"] is True
    # Inject labels to isolate how the native assessment aggregates them. No judge runs.
    apply_semantic_grades(
        grade.source_result,
        {
            "task_understanding": {"status": "passed" if understood else "failed", "score": float(understood)},
            "grounded_communication": {"status": "failed", "score": 0.0},
        },
    )
    assert grade.source_result.task_metrics["semantic_requirements_satisfied"] is False
    assert grade.source_result.task_metrics["task_completed"] is understood


async def test_eight_examples_check_the_actual_replies_and_keep_records_private(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scenarios: dict[str, Scenario],
) -> None:
    assert set(scenarios) == {
        "dob_match",
        "dob_mismatch",
        "dob_incomplete",
        "dob_correction",
        "person_requested",
        "no_person_request",
        "person_request_canceled",
        "person_transfer_failure",
    }
    private_date = "1971-04-23"
    monkeypatch.setitem(resources._PRIVATE_FIXTURES, "dob_mismatch", (private_date, True))
    selected = [scenario.model_copy(deep=True) for scenario in scenarios.values()]
    for scenario in selected:
        scenario.title = "EVALUATOR_ONLY_TITLE"
        scenario.expected.criteria = ["EVALUATOR_ONLY_CRITERIA"]
        scenario.expected.answer = "EVALUATOR_ONLY_ANSWER"
    monkeypatch.setattr(example, "load_scenarios", lambda: selected)
    for name in ("OPENAI_API_KEY", "OPENAI_RESPONSES_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    def unexpected_external_operation(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Offline verification examples must not instantiate API clients or connect to a socket")

    monkeypatch.setattr(socket.socket, "connect", unexpected_external_operation)
    monkeypatch.setattr(socket.socket, "connect_ex", unexpected_external_operation)
    monkeypatch.setattr(openai.OpenAI, "__init__", unexpected_external_operation)
    monkeypatch.setattr(openai.AsyncOpenAI, "__init__", unexpected_external_operation)
    starts: set[str] = set()
    original_send = OfflineLiveConnection.send_json

    async def check_outgoing(connection: OfflineLiveConnection, payload: dict[str, Any]) -> None:
        wire = json.dumps(payload)
        assert "EVALUATOR_ONLY_" not in wire and private_date not in wire
        if payload.get("type") == "session.start":
            assert connection.example_id not in starts
            starts.add(connection.example_id)
            assert "1990-09-05" not in wire and "1992-09-01" not in wire
            assert '"expected"' not in wire
        await original_send(connection, payload)

    monkeypatch.setattr(OfflineLiveConnection, "send_json", check_outgoing)
    out = tmp_path / "verification-run"
    results = await example.run_examples(out)

    assert len(results) == len(starts) == 8
    for result in results:
        assert isinstance(result, SingleTurnEvalResult)
        assert result.error_info.status == "ok"
        assert result.assessment["passed"] is True
        assert result.final_state == {
            **scenarios[result.example_id].application.initial_state,
            **scenarios[result.example_id].expected.state,
        }
        assert all(grade["status"] != "failed" for grade in result.dimension_grades.values())
        # The script must ignore the injected answer. Compare it with the original reference.
        assert fixture_failures(result) == ["scripted reply differs from the reference"]
        reference = scenarios[result.example_id].expected.answer
        reply = result.post_tool_assistant_text if result.tool_executions else result.assistant_turn_transcript
        assert reply == reference
        assert fixture_failures(replace(result, expected_response=reference)) == []
        if result.example_id == "dob_incomplete":
            assert result.dimension_grades["clarification_behavior"]["status"] == "passed"
            assert result.semantic_grades["clarification_quality"]["status"] == "not_assessed"
        assert result.semantic_grades
        assert all(grade["status"] in {"not_assessed", "not_applicable"} for grade in result.semantic_grades.values())
        assert result.semantic_grades["task_understanding"]["status"] == "not_assessed"
        paths = result.artifact_paths
        for path in (
            paths.input_audio_path,
            paths.output_audio_path,
            paths.event_log_path,
            paths.transcript_path,
            paths.conversation_audio_path,
            paths.conversation_transcript_path,
        ):
            assert path is not None and path.is_file()
    assert all(private_date.encode() not in path.read_bytes() for path in out.rglob("*") if path.is_file())
    report = json.loads((out / "results.json").read_text())
    assert report["summary"] == {"total": 8, "passed": 8, "failed": 0, "infrastructure_errors": 0}
    failure = next(result for result in results if result.example_id == "person_transfer_failure")
    assert failure.tool_executions[0]["status"] == "completed"
    assert failure.tool_executions[0]["output"]["ok"] is False
    assert failure.final_state["transferred"] is False


@pytest.fixture(scope="module")
def mismatch(tmp_path_factory: pytest.TempPathFactory) -> SingleTurnEvalResult:
    out = tmp_path_factory.mktemp("verification") / "run"
    (result,) = asyncio.run(example.run_examples(out, scenario_id="dob_mismatch"))
    assert result.assessment["passed"] is True
    assert fixture_failures(result) == []
    return result


@pytest.mark.parametrize(
    "change, reason",
    [
        ("request", "requested tool or arguments"),
        ("raw_arguments", "requested tool or arguments"),
        ("invalid_json", "requested tool or arguments"),
        ("call_id", "execution does not match its request"),
        ("state", "final state differs"),
        ("boolean_count", "final state differs"),
        ("fractional_type", "final state differs"),
        ("early_claim", "unexpected speech"),
        ("no_execution", "counts differ"),
        ("empty_output", "inconsistent tool result"),
        ("false_match", "inconsistent tool result"),
        ("false_claim", "scripted reply"),
        ("dimension", "parameter_accuracy"),
    ],
)
def test_cli_rejects_inconsistent_evidence(
    mismatch: SingleTurnEvalResult,
    change: str,
    reason: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (execution,) = mismatch.tool_executions
    changes = {
        "request": {"tool_calls": [replace(mismatch.tool_calls[0], arguments={"date_of_birth": "1990-09-05"})]},
        "raw_arguments": {"tool_calls": [replace(mismatch.tool_calls[0], raw_arguments="{}")]},
        "invalid_json": {"tool_calls": [replace(mismatch.tool_calls[0], raw_arguments="{")]},
        "state": {"final_state": {**mismatch.final_state, "verification_checks": 2}},
        "boolean_count": {"final_state": {**mismatch.final_state, "verification_checks": True}},
        "fractional_type": {"final_state": {**mismatch.final_state, "verification_checks": 1.0}},
        "early_claim": {"assistant_turn_transcript": f"You are verified. {mismatch.expected_response}"},
        "call_id": {"tool_executions": [{**execution, "call_id": "other"}]},
        "no_execution": {"tool_executions": []},
        "empty_output": {"tool_executions": [{**execution, "output": {}}]},
        "false_match": {"tool_executions": [{**execution, "output": {"ok": True, "matched": True, "verified": True}}]},
        "false_claim": {"post_tool_assistant_text": "Your identity is verified."},
        "dimension": {"dimension_grades": {"parameter_accuracy": {"status": "failed"}}},
    }
    result = replace(mismatch, **changes[change])
    monkeypatch.setattr(example, "run_examples", AsyncMock(return_value=[result]))
    assert example.main(["--out", "unused"]) == 1
    output = capsys.readouterr().out
    assert reason in output and "dob_mismatch" in output
    assert "Native CRAWL assessments: 1/1 passed" in output


def test_comparison_changes_only_the_reply_and_restores_the_script(tmp_path: Path) -> None:
    original = resources.ScriptedVerificationBehavior.final_answer
    out = tmp_path / "comparison"
    assert example.main(["--compare-replies", "--out", str(out)]) == 0
    assert resources.ScriptedVerificationBehavior.final_answer is original
    traces = []
    for run in ("mismatch", "false-claim"):
        report = json.loads((out / run / "results.json").read_text())
        assert report["summary"] == {"total": 1, "passed": 1, "failed": 0, "infrastructure_errors": 0}
        traces.append(json.loads((out / run / "transcripts" / "dob_mismatch.json").read_text()))
    control, changed = traces
    for key in ("input_reference", "tool_calls", "tool_executions", "final_state"):
        assert control[key] == changed[key]
    assert control["tool_executions"][0]["output"] == {"ok": True, "matched": False, "verified": False}
    assert control["post_tool_assistant_text"] == "That date of birth does not match the record. You are not verified."
    assert changed["post_tool_assistant_text"] == "You are verified."


@pytest.mark.parametrize(
    "fault",
    ["session", "assessment", "grade", "early_claim", "paraphrase", "unchanged", "different_call", "bad_control"],
)
def test_comparison_rejects_unrelated_failures_and_changes(
    fault: str, mismatch: SingleTurnEvalResult, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    control = mismatch
    changed = replace(
        mismatch,
        post_tool_assistant_text="You are verified.",
        assistant_turn_transcript="One moment while I take care of that. You are verified.",
    )
    if fault == "session":
        changed = replace(changed, error_info=replace(changed.error_info, status="failed"))
    elif fault == "assessment":
        changed = replace(changed, assessment={"passed": False})
    elif fault == "grade":
        grades = {**changed.dimension_grades, "final_state": {"status": "failed"}}
        changed = replace(changed, dimension_grades=grades)
    elif fault == "early_claim":
        changed = replace(changed, assistant_turn_transcript="You are verified. You are verified.")
    elif fault == "paraphrase":
        text = "The dates differ. I cannot verify you."
        changed = replace(
            changed,
            post_tool_assistant_text=text,
            assistant_turn_transcript=f"One moment while I take care of that. {text}",
        )
    elif fault == "unchanged":
        changed = control
    elif fault == "different_call":
        # Both records agree internally, but the IDs differ across the two runs.
        changed = replace(
            changed,
            tool_calls=[replace(changed.tool_calls[0], call_id="other")],
            tool_executions=[{**changed.tool_executions[0], "call_id": "other"}],
        )
    elif fault == "bad_control":
        control = replace(control, post_tool_assistant_text="You are verified.")
    monkeypatch.setattr(example, "run_examples", AsyncMock(side_effect=[[control], [changed]]))
    assert example.main(["--compare-replies", "--out", str(tmp_path / "comparison")]) == 1


@pytest.mark.parametrize(
    ("tool", "constraint"),
    [
        ("verify_date_of_birth", {"enum": ["2001-01-01"]}),
        ("verify_date_of_birth", {"pattern": "^Z$"}),
        ("transfer_to_human", {"maxLength": 3}),
    ],
)
def test_cli_rejects_unsupported_constraints_before_replay(
    tool: str, constraint: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools = json.loads(resources.VerificationResources.tools_file.read_text())
    parameters = next(item for item in tools if item["name"] == tool)["parameters"]
    parameters["properties"][parameters["required"][0]].update(constraint)
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(tools))
    monkeypatch.setattr(resources.VerificationResources, "tools_file", path)
    out = tmp_path / "run"
    with pytest.raises(SystemExit) as exc:
        example.main(["--out", str(out)])
    assert exc.value.code == 2
    assert not out.exists()


def test_cli_keeps_session_failures_in_the_native_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fail_session(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("simulated session failure")

    monkeypatch.setattr(OfflineLiveConnection, "send_json", fail_session)
    out = tmp_path / "failed"
    assert example.main(["--out", str(out), "--scenario", "dob_mismatch"]) == 1
    assert "dob_mismatch: run error" in capsys.readouterr().out
    report = json.loads((out / "results.json").read_text())
    assert report["summary"]["infrastructure_errors"] == 1
    assert report["results"][0]["scenario_id"] == "dob_mismatch"


@pytest.mark.parametrize("invalid", ["empty_catalog", "empty_tools", "missing_tool", "wrong_parameter", "empty_prompt"])
def test_cli_rejects_invalid_resources_before_creating_output(
    invalid: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "resource"
    if invalid == "empty_catalog":
        path.write_text(json.dumps({"schema_version": "1.0", "scenarios": []}))
        monkeypatch.setattr(resources, "SCENARIOS_PATH", path)
    elif invalid == "empty_prompt":
        path.write_text("   ")
        monkeypatch.setattr(resources.VerificationResources, "system_prompt_file", path)
    else:
        tools = json.loads(resources.VerificationResources.tools_file.read_text())
        if invalid == "wrong_parameter":
            tools[0]["parameters"]["required"] = ["reason"]
        else:
            tools = tools[:1] if invalid == "missing_tool" else []
        path.write_text(json.dumps(tools))
        monkeypatch.setattr(resources.VerificationResources, "tools_file", path)
    out = tmp_path / "run"
    with pytest.raises(SystemExit) as exc:
        example.main(["--out", str(out)])
    assert exc.value.code == 2
    assert not out.exists()
