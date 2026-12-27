"""Check the known offline scripts independently of CRAWL's native assessment."""

from __future__ import annotations

import json
from typing import Any

from shared.single_turn.types import SingleTurnEvalResult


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

    # Only these fixed scripts have one exact reference reply. Exclude any pre-tool acknowledgment.
    reply = result.post_tool_assistant_text if expected else result.assistant_turn_transcript
    if reply != result.expected_response:
        failures.append("scripted reply differs from the reference")
    if result.final_state != result.expected_final_state:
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
