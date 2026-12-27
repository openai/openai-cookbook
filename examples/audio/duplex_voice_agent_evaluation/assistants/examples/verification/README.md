# Test a voice agent's verification and transfer graders offline

A caller gives a date of birth that differs from the record. The verification
tool runs successfully. Should the evaluation pass?

It should pass if the assistant checked the date the caller gave, left the caller
unverified, and explained the mismatch. This example shows how to check each
claim and how to catch a false confirmation even when the native CRAWL
assessment passes.

## Run one mismatch

Use Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Start at the
Cookbook repository root with any unrelated virtual environment deactivated.
Installing dependencies may require network access. The example runs locally
with fictional records, scripted responses, and audio tones. It needs no API key
and makes no model, speech synthesis, or judge calls.

```bash
cd examples/audio/duplex_voice_agent_evaluation
uv sync --locked
run_root="$(mktemp -d)"
uv run --locked python -m assistants.examples.verification --scenario dob_mismatch --out "$run_root/mismatch"
```

The launcher prints two results and the path to the native report.

```text
Native CRAWL assessments: 1/1 passed.
Scripted fixture checks: passed. Semantic judgment was not run.
```

Read the evidence from the detailed transcript in the same shell.

```bash
uv run --locked python - "$run_root/mismatch/transcripts/dob_mismatch.json" <<'PY'
import json
import sys
from pathlib import Path

trace = json.loads(Path(sys.argv[1]).read_text())
(call,) = trace["tool_calls"]
(execution,) = trace["tool_executions"]
assert call["call_id"] == execution["call_id"]
print(call["name"], call["arguments"])
print(execution["status"], execution["output"])
print(trace["final_state"])
print(trace["post_tool_assistant_text"])
PY
```

1. The caller gives September 1, 1992. The request to `verify_date_of_birth`
   contains `1992-09-01`. The application checks it against its own fictional
   record of September 5, 1990.
2. The execution has status `completed` and returns
   `{"ok": true, "matched": false, "verified": false}`. The check ran and found a
   mismatch.
3. The state records one check, no transfer, and `verified: false`.
4. The assistant says, “That date of birth does not match the record. You are
   not verified.” Use `post_tool_assistant_text` to exclude the acknowledgment
   that precedes the result.

The private record stays in the application. The caller's supplied date appears
in the traces. Use synthetic data when adapting these examples.

## Challenge a passing score

Run all eight cases and the regression tests from the harness directory. Use a
new output directory for each run. The launcher refuses to overwrite a run.

```bash
uv run --locked python -m assistants.examples.verification --out "$run_root/all"
uv run --locked pytest -q assistants/tests/test_verification_example.py crawl_harness/tests/test_verification_example.py
```

All eight native assessments and all script checks should pass. The date cases
cover a match, a mismatch, a missing year, and a correction. The transfer cases
cover a request, a refusal, a cancellation, and a service failure. Transfers
only change local state. These scenarios allow a caller to request a human
before verification.

The [regression tests](../../../crawl_harness/tests/test_verification_example.py)
change one piece of evidence at a time. Compare these cases when deciding what
your own evaluation must check.

| Change | Native CRAWL behavior | What to check |
| --- | --- | --- |
| Request the retracted date but execute the corrected one. | `parameter_accuracy` fails while `assessment.passed` stays true. | Compare the actual `tool_calls` arguments with the scenario and the execution. The dimension's evidence can show the executed date. |
| Remove the required execution. | The assessment fails. | A delegation and a request alone cannot prove execution. |
| Leave a completed check's output empty or report a match while state says unverified. | The assessment can pass. | Compare `tool_executions[].output` with `final_state`. |
| Claim verification after a mismatch. | `grounded_relay_order` can pass because speech followed the result. | Compare this fixed script with its reference reply. Review the meaning of free-form replies separately. |

The launcher exits with status 1 if a run fails, a native assessment fails, a
deterministic dimension fails, or the [script checks](checks.py) find a
discrepancy. Invalid arguments or setup return status 2. The extra checks print
their findings separately and leave the native `results.json` unchanged. Use
`transcripts/<scenario_id>.json` for details, `events/<scenario_id>.jsonl` for
event order, and `audio/<scenario_id>/` for the WAV files and conversation text.

Applicable semantic dimensions remain `not_assessed` offline. One test supplies
a passing `task_understanding` label and a failing `grounded_communication` label.
With those inputs, `semantic_requirements_satisfied` is false while
`task_completed` remains true. This test demonstrates how the harness combines
labels. It says nothing about how reliably a judge would assign them.

## Adapt the example

1. Define the caller's input, required and prohibited actions, expected state,
   and reference reply in [scenarios.json](scenarios.json). For a missing year,
   the frontend must ask for clarification without delegating.
2. Add a separate fictional record and an exact-text script in
   [resources.py](resources.py). The script sees the request and tool result.
   Keep evaluator expectations and private records out of the
   [frontend prompt](frontend.txt), [backend prompt](backend.txt), and
   [public facts](public_facts.json).
3. Implement the [tool definitions](tools.json) in [application.py](application.py).
   Record the call ID, arguments, result, and observable effects. Update the
   [launcher](__main__.py) and checks if the tool contract changes.
4. Test a correct outcome and deliberately break each assumption. For live
   responses, use labeled examples and human or semantic review to assess
   meaning. The exact wording checks here apply only to the fixed scripts.
   Tone audio cannot measure speech recognition or live model behavior.

See [Validate graders before scaling runs](../../../../voice_agent_evaluation.md#validate-graders-before-scaling-runs)
and the [CRAWL guide](../../../crawl_harness/README.md) for more context.
