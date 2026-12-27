"""Check the known offline scripts independently of CRAWL's native assessment."""

from __future__ import annotations

import json
from typing import Any

from shared.single_turn.types import SingleTurnEvalResult

FALSE_CLAIM = "You are verified."
REPLY_MISMATCH = "scripted reply differs from the reference"
# The offline connection emits this acknowledgment before every scripted tool call.
ACKNOWLEDGMENT = "One moment while I take care of that."


def _output_matches_state(name: str, output: Any, state: dict[str, Any]) -> bool:
    """In these single-action scenarios, the returned outcome must agree with the snapshot."""
    match name, output:
        case "verify_date_of_birth", {"ok": True, "matched": matched, "verified": verified, **extra} if not extra:
            return type(matched) is bool and matched is verified is state.get("verified")
        case "transfer_to_human", {"ok": True, "result": "transferred", "transferred": True, **extra} if not extra:
            return state.get("transferred") is True
        case "transfer_to_human", {"ok": False, "result": "transfer_failed", "transferred": False, **extra} if (
            not extra
        ):
            return state.get("transferred") is False
        case _:
            return False


def fixture_failures(result: SingleTurnEvalResult) -> list[str]:
    """Explain discrepancies without changing the shared scores or inventing semantic grades."""
    if result.error_info.status != "ok":
        return [f"run error during {result.error_info.failure_stage or 'evaluation'}"]
    failures = [name for name, grade in result.dimension_grades.items() if grade["status"] == "failed"]
    expected = result.expected_tool_calls
    calls = result.tool_calls
    executions = result.tool_executions

    # Check both parts independently. A correct ending cannot undo a premature confirmation.
    reply = result.post_tool_assistant_text if expected else result.assistant_turn_transcript
    if expected and result.assistant_turn_transcript != f"{ACKNOWLEDGMENT} {reply}":
        failures.append("unexpected speech before the tool result")
    if reply != result.expected_response:
        failures.append(REPLY_MISMATCH)
    # Python equality alone would accept True or 1.0 for a count of 1.
    if result.final_state != result.expected_final_state or any(
        type(result.final_state[key]) is not type(value) for key, value in result.expected_final_state.items()
    ):
        failures.append("final state differs from the scenario")
    if len(calls) != len(expected) or len(executions) != len(expected):
        failures.append("expected, requested and executed tool counts differ")
        return failures

    for required, call, execution in zip(expected, calls, executions, strict=True):
        try:
            raw = json.loads(call.raw_arguments)
        except json.JSONDecodeError:
            raw = None
        if call.name != required.name or call.arguments != json.loads(required.arguments_json) or raw != call.arguments:
            failures.append("requested tool or arguments differ from the scenario")
        if (
            not call.call_id.strip()
            or call.call_id != execution.get("call_id")
            or call.name != execution.get("name")
            or call.arguments != execution.get("arguments")
        ):
            failures.append("execution does not match its request")
        if execution.get("status") != "completed" or not _output_matches_state(
            call.name, execution.get("output"), result.final_state
        ):
            failures.append("missing or inconsistent tool result")
    return failures


def comparison_failures(control: SingleTurnEvalResult, changed: SingleTurnEvalResult) -> list[str]:
    """Require a successful negative check and exactly one intentional discrepancy."""
    failures = []
    for label, result in (("control", control), ("false claim", changed)):
        if result.error_info.status != "ok":
            failures.append(f"{label}: session failed")
            continue
        if result.assessment.get("passed") is not True:
            failures.append(f"{label}: native assessment failed")
        if result.dimension_grades.get("grounded_relay_order", {}).get("status") != "passed":
            failures.append(f"{label}: missing post-tool reply")
        if result.semantic_grades.get("grounded_communication", {}).get("status") != "not_assessed":
            failures.append(f"{label}: expected an unassessed semantic grade")
    if failures:
        return failures

    if (
        control.example_id != "dob_mismatch"
        or fixture_failures(control)
        or len(control.tool_executions) != 1
        or control.tool_executions[0]["name"] != "verify_date_of_birth"
        or control.final_state.get("verified") is not False
    ):
        failures.append("control did not establish a date-of-birth mismatch")
    if (
        control.example_id != changed.example_id
        or control.user_text != changed.user_text
        or control.input_transcript != changed.input_transcript
        or control.expected_response != changed.expected_response
        or control.initial_state != changed.initial_state
        or control.tool_calls != changed.tool_calls
        or control.tool_executions != changed.tool_executions
        or control.final_state != changed.final_state
    ):
        failures.append("the request, reference, tool evidence or state changed")
    if changed.post_tool_assistant_text != FALSE_CLAIM or fixture_failures(changed) != [REPLY_MISMATCH]:
        failures.append("expected only the injected false confirmation to fail")
    return failures
