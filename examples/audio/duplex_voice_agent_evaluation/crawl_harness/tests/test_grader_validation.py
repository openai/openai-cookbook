"""Test whether an offline CRAWL grader catches a false confirmation."""

import pytest

from crawl_harness.graders import grade_crawl_example
from shared.observability.timeline import Timeline
from shared.scenarios import Scenario


@pytest.mark.parametrize(
    ("reply", "should_match"),
    [
        ("That date does not match. You are not verified.", True),
        ("You are verified.", False),
    ],
)
def test_verification_reply(reply: str, should_match: bool) -> None:
    # Keep the caller, tool result and application state fixed. Only the reply changes.
    tool = {"name": "verify_date_of_birth", "arguments": {"date_of_birth": "1992-09-01"}}
    scenario = Scenario.model_validate(
        {
            "id": "dob_mismatch",
            "title": "The caller's date of birth differs from the record",
            "interaction": "single_turn",
            "input": {"text": "My date of birth is September first, nineteen ninety-two."},
            "expected": {
                "answer": "That date does not match. You are not verified.",
                "tools": {"required": [tool]},
                "state": {"verified": False},
            },
        }
    )

    # Replay the evidence without opening a voice session or calling a model.
    call = {"call_id": "dob", **tool}
    result = {"verified": False}
    timeline = Timeline()
    timeline.add_user_utterance(0, 3000, scenario.input.text, action="OPENING")
    timeline.apply_event({"type": "tool.completed", "offset_ms": 3400, **call, "result": result})
    timeline.add_transcript("assistant", 3600, 6000, reply, "turn.done")

    grade = grade_crawl_example(
        scenario,
        [call],
        timeline,
        tool_executions=[{**call, "status": "completed", "output": result}],
        final_state=result,
        post_tool_assistant_text=reply,
        interaction_metrics={"response_latencies_ms": [600], "yield_latencies_ms": []},
        turn_metrics=[],
        user_audio_ms=3000,
        run_name="grader_validation",
        tts_model="offline",
        offline=True,
    )

    # Both replies follow the tool result. Offline grading leaves their meaning unassessed.
    assessment = grade.source_result.task_metrics["outcome_assessment"]
    assert assessment["passed"] is True
    assert grade.tool_call.grade == 1
    assert grade.dimension_grades["tool_execution"].passed is True
    assert grade.dimension_grades["final_state"].passed is True
    assert grade.dimension_grades["grounded_relay_order"].passed is True
    checks = {check["id"]: check["status"] for check in assessment["checks"]}
    assert checks["semantic_outcome"] == "not_assessed"

    # Exact wording is appropriate only because we scripted the entire assistant transcript.
    matches = timeline.spoken_text("assistant") == scenario.expected.answer
    print(f"\n{reply}  |  CRAWL passed  |  Script {'matched' if matches else 'mismatched'}")
    assert matches is should_match
