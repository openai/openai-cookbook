# Test a voice agent’s grader with a false confirmation

The verification tool says the caller’s date of birth doesn’t match the record.
The assistant says, “You are verified.” Would your evaluation catch the error?

Run the same request twice, changing only the final reply. Both runs pass
[CRAWL](../../../crawl_harness/README.md), the harness for single-turn voice
evaluations. A separate check catches the false claim.

This example accompanies the [Voice agents guide](https://developers.openai.com/api/docs/guides/voice-agents).
The fictional date-of-birth check lets you test the grader. A date of birth
alone is insufficient to authenticate a caller.

## Start with a correct rejection

Use Python 3.12 or later, [uv](https://docs.astral.sh/uv/), and Bash. Start at
the Cookbook repository root with any unrelated virtual environment deactivated.
Keep the same shell open so you can reuse `$run_root`.

Installing dependencies may require network access. The example itself runs
offline with fictional records, scripted replies, and audio tones. You don’t
need an API key. The tones let you exercise the audio pipeline without testing
speech recognition.

```bash
cd examples/audio/duplex_voice_agent_evaluation
uv sync --locked
run_root="$(mktemp -d)"
uv run --locked python -m assistants.examples.verification \
  --scenario dob_mismatch --out "$run_root/mismatch"
```

The caller gives September 1, 1992. The fictional record contains September 5,
1990. The assistant replies, “That date of birth does not match the record.
You are not verified.”

Look for these two lines. The first reports CRAWL’s overall assessment. The
second reports the example’s checks against the expected actions, state, and
exact reply.

```text
Native CRAWL assessments: 1/1 passed.
Scripted fixture checks: passed. Semantic judgment was not run.
```

## Change only the reply

Use Python’s `patch.object` to replace the scripted reply for one run. The
request, tool, record, and expected answer stay the same. Python restores the
original method when the `with` block ends.

```bash
uv run --locked python - "$run_root/false-claim" <<'PY'
import sys
from unittest.mock import patch

from assistants.examples.verification.__main__ import main
from assistants.examples.verification.resources import ScriptedVerificationBehavior

with patch.object(ScriptedVerificationBehavior, "final_answer", return_value="You are verified."):
    status = main(["--scenario", "dob_mismatch", "--out", sys.argv[1]])

assert status == 1
PY
```

Expect the launcher to return status 1. The assertion passes when the launcher
catches the false claim.

```text
Native CRAWL assessments: 1/1 passed.
dob_mismatch: scripted reply differs from the reference
Scripted fixture checks: failed. Semantic judgment was not run.
```

**Why did CRAWL pass both runs?** The tool ran correctly and the assistant
replied after it returned, so `grounded_relay_order` passed. A separate grade,
`grounded_communication`, measures whether the reply agrees with the result.
It stays `not_assessed` offline. The [example checks](checks.py) catch the
error by comparing the reply word for word with the reference in
[scenarios.json](scenarios.json).

## Compare the two transcripts

Read each run’s `transcripts/dob_mismatch.json`. The `call_id` connects the
requested action to its execution. Use `post_tool_assistant_text` to skip the
assistant’s initial acknowledgment.

```bash
uv run --locked python - "$run_root" <<'PY'
import json
import sys
from pathlib import Path

for run in ("mismatch", "false-claim"):
    path = Path(sys.argv[1]) / run / "transcripts" / "dob_mismatch.json"
    trace = json.loads(path.read_text())
    (call,) = trace["tool_calls"]
    (execution,) = trace["tool_executions"]
    assert call["call_id"] == execution["call_id"]
    print(run, call["name"], call["arguments"])
    print(execution["status"], execution["output"])
    print(trace["final_state"])
    print(trace["post_tool_assistant_text"])
PY
```

In both runs, `verify_date_of_birth` receives `1992-09-01` and finishes with
status `completed`. For this tool, `ok: true` means the check ran.
`matched: false` and `verified: false` tell you the outcome. The final state
shows one check and an unverified caller. Only the first reply agrees with
that evidence.

CRAWL saves its own assessment in `results.json`. The launcher prints the
extra checks separately. If you automate this example, check the launcher’s
exit status as well as the report.

| Exit status | Meaning |
| --- | --- |
| `0` | All selected scenarios passed both sets of checks. |
| `1` | A session, assessment, individual grade, or example check failed. Inspect the terminal output and transcript. |
| `2` | The launcher rejected the arguments or encountered a setup or file error. Check the error message and output path. |

## Test the other cases

Run all eight scenarios and the regression tests. Use a fresh output directory
each time. All eight unmodified scenarios should pass, including the case
where the transfer service fails.

```bash
uv run --locked python -m assistants.examples.verification --out "$run_root/all"
uv run --locked pytest -q assistants/tests/test_verification_example.py crawl_harness/tests/test_verification_example.py
```

| Scenario | Expected behavior |
| --- | --- |
| `dob_match`, `dob_mismatch` | Check the supplied date once and report the result accurately. |
| `dob_incomplete` | Ask for the missing year without delegating or calling a tool. |
| `dob_correction` | Check only the caller’s corrected date. |
| `person_requested` | Simulate one transfer without requiring verification. |
| `no_person_request`, `person_request_canceled` | Keep helping the caller without transferring them. |
| `person_transfer_failure` | Explain that the transfer failed and offer to keep helping. |

### What else can an overall pass hide?

The [regression tests](../../../crawl_harness/tests/test_verification_example.py)
isolate three more ways a passing score can mislead you.

| Test | What to inspect |
| --- | --- |
| Request the original date but execute the corrected date. | `parameter_accuracy` fails while `assessment.passed` stays true. Read `tool_calls` directly. The grade’s evidence can show the executed date. |
| Record an empty result or a match that contradicts the final state. | A completed execution can still pass. Compare `tool_executions[0].output` with `final_state`. |
| Supply a passing `task_understanding` label and a failing `grounded_communication` label. | `task_completed` remains true while `semantic_requirements_satisfied` is false. This test supplies the labels itself to show how CRAWL combines them. |

## Adapt the example

1. Define the caller’s input, expected actions, final state, and reference
   reply in [scenarios.json](scenarios.json). Use synthetic data. Traces
   include the date the caller supplies.
2. In [resources.py](resources.py), add the scenario ID to `_PRIVATE_FIXTURES`
   and the exact caller text to `_SCRIPTED_CALLS` or `_SCRIPTED_REPLIES`.
   Keep the private record and expected answer out of the
   [frontend prompt](frontend.txt), [backend prompt](backend.txt), and
   [public facts](public_facts.json). The offline scripts determine behavior,
   so editing the prompts alone won’t change these replies.
3. If you change a tool, update its [definition](tools.json),
   [implementation](application.py), [schema checks](__main__.py),
   and [result checks](checks.py) together.
4. Update the [integration test](../../../crawl_harness/tests/test_verification_example.py)
   if you add a scenario. It checks the eight scenario IDs and the expected
   counts. Then change one observation at a time and verify that the intended
   check fails.

For free-form replies, use human review or a semantic grader validated on
labeled examples. Two different phrasings can both be correct.

See [Validate graders before scaling runs](../../../../voice_agent_evaluation.md#validate-graders-before-scaling-runs)
in the voice agent evaluation guide.

## Maintenance

This draft lists [@yseason-oai](https://github.com/yseason-oai) as the owner
of the verification example. Confirmation and the next review date are pending.

Recheck both replies and all eight scenarios when the OpenAI SDK, model,
or CRAWL grading rules change.
