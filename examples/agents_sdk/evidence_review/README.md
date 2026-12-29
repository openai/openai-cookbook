# Use memory and compaction to review evidence across agent runs

A note says a vendor exception received verbal approval. A later message says Finance Ops approval was still pending when the payment went out. Can an agent explain what changed without claiming that a later review never happened?

Use the [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/running-agents) to work through five synthetic documents in three batches. Give the reviewer a reusable preference, compact the active session, and check the final memo against the original documents.

| What to keep | Where it lives | When to use it |
| --- | --- | --- |
| The reviewer's preferred layout | `preference.json` | Start another review with the same layout. |
| Evidence and earlier observations | An in-memory SQLite session | Continue the current case after compaction. |
| A draft with citations | `review.json` | Check the findings against the original records. |

## Inspect a review without an API key

Start in a Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run installs the pinned packages. These commands use a fixed preference and a sample memo. They run the citation checks locally and skip model calls and compaction.

```bash
cd examples/agents_sdk/evidence_review
uv run --no-env-file --python 3.14 --locked python evidence_review.py remember --out outputs/offline-layout
uv run --no-env-file --python 3.14 --locked python evidence_review.py review --preference outputs/offline-layout/preference.json --out outputs/offline-case
```

Open `outputs/offline-case/review.json`. The open question comes first. Compare its quote with `ACME-B2-001` in [documents.json](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/evidence_review/documents.json). Internal Audit asked for confirmation. The document gives no answer. The expected value for `subsequent_review` is `unknown`.

To check the approval status at release, start `uv run --no-env-file --python 3.14 --locked python` in the same directory. Compare the memo's clarification with the original approval thread.

```python
import json
from pathlib import Path

from evidence_review import load_documents

review = json.loads(Path("outputs/offline-case/review.json").read_text())
memo = review["memo"]
finding = next(s for s in memo["sections"] if s["section"] == "clarification")
source = finding["source"]
assert finding["quote"] in load_documents()[source]
print(source, finding["quote"])
print("At release:", memo["finance_approval_at_release"])
print("Later review:", memo["subsequent_review"])
print("Checkpoint:", json.dumps(review["checkpoint"]))
```

```text
ACME-B2-002 Finance Ops approval was still pending
At release: pending
Later review: unknown
Checkpoint: null
```

The thread establishes what was pending at release. You'd need a later record to tell whether Finance Ops completed the review.

## Save a reusable preference

Set `OPENAI_API_KEY` for a project that can use `gpt-6.3-astra` and Responses compaction. The next two commands make five paid requests in a successful run. They send synthetic feedback, evidence, and session context to OpenAI. The script disables tracing, uses `store=False` for agent responses, and exposes no shell or file tools. Keep the generated files private and remove each output directory after inspection. Use fresh paths if you rerun a command.

The reviewer wants unanswered questions at the top. Send that feedback in one request.

```bash
uv run --no-env-file --python 3.14 --locked python evidence_review.py remember --live --out outputs/layout
```

Inspect `outputs/layout/preference.json` before using it. Expect `{"layout": "questions_first"}`. The only other allowed value is `chronological`. The application rejects extra fields and maps each value to a fixed instruction. This keeps investigation details and free-form instructions out of reusable memory.

For workflows that need a sandbox to maintain its own memory files, see [sandbox agents](https://developers.openai.com/api/docs/guides/agents/sandboxes). In this example, the application controls all file access.

## Compact the active case

Start a separate process with the reviewed preference. The next command makes three agent calls and one compaction request.

```bash
uv run --no-env-file --python 3.14 --locked python evidence_review.py review --live --preference outputs/layout/preference.json --out outputs/case
```

In [evidence_review.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/evidence_review/evidence_review.py), the first call reviews the payment policy and exception note. The second adds the audit request and the approval thread. The code then forces a checkpoint in the same session.

```python
before = await session.get_items()
await session.run_compaction({"force": True})
after = await session.get_items()
```

The sample disables automatic triggers so you can observe one checkpoint on a small fixture. It checks for an encrypted compaction item before sending the remediation plan in the final turn. The SDK can retain earlier user messages. The item counts in `checkpoint` tell you about the shape of the history. Measure token usage separately when evaluating savings.

Compare the `null` checkpoint in the offline memo with the result of `test_compact_before_final_batch` in [the offline tests](./test_evidence_review.py). The test runs the SDK with scripted replies.

```json
{"items_before": 4, "items_after": 1}
```

In this test, one simulated compaction item replaces two user messages and two replies. The final request includes that item and the new document `ACME-B3-001`. The test checks which items reach the agent. The encrypted content stays opaque in a live run, and the counts can differ.

## Verify what changed

Open `outputs/case/review.json`. Look for the open question first, followed by the evidence behind the initial note, clarification, and next step. Compare the five quoted passages with the source documents.

- The exception note records verbal approval. It leaves the Finance Ops log unconfirmed.
- The approval thread identifies Legal's approval. Finance Ops approval was pending at release.
- The remediation plan calls for reconciliation. It doesn't establish whether anyone completed the later review.

The sample checks each source ID, literal quote, and the two expected statuses for this fixture. A person still needs to decide whether the text supports each assessment. The [offline example](#run-offline) explains how to test the checkpoint and diagnose a failed review.

## Run offline

Follow the [offline review](#inspect-a-review-without-an-api-key) with Python 3.14 and uv. The first run installs the packages in [pyproject.toml](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/evidence_review/pyproject.toml). Use a fresh output directory for each command. Then run the tests from `examples/agents_sdk/evidence_review`.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -v
```

Inspect `outputs/offline-case/review.json`. The fixed [sample memo](./example_memo.json) has five citations to [synthetic documents](./documents.json). The first section is `open_question` and `checkpoint` is `null`. The tests use the real SDK runner and session with simulated model and compaction replies.

## Run live

Set `OPENAI_API_KEY` in the environment for a project with access to `gpt-6.3-astra` and the Responses compaction endpoint. The two commands below send synthetic data to OpenAI. A successful run makes five paid requests. The agent has no tools. The application writes files locally, disables tracing, and requests `store=False` on agent calls. Keep the outputs private. Remove the directories you created when you finish.

First classify the reviewer's feedback in one model call.

See [Save a reusable preference](#save-a-reusable-preference) for the command.

Check `outputs/layout/preference.json`. Expect the single field `layout` with value `questions_first`. Choose `chronological` instead to put the policy first. The preference cannot carry case evidence. The application reads it in a separate process and supplies a fixed instruction for that layout.

Now review three batches in order. [evidence_review.py](evidence_review.py) calls the agent once per batch and compacts the session between batches two and three.

See [Compact the active case](#compact-the-active-case) for the command.

Inspect `outputs/case/review.json`. Confirm a checkpoint, five source IDs with exact quotations, a pending Finance Ops approval at release, and an unknown subsequent review. The file stays marked `review_required` because a quote can match and still support a different conclusion.

If the run fails, check API permissions, the input layout and the sample documents. The script stops when compaction lacks an encrypted checkpoint or a fixture check fails. It leaves no approved memo. A retry in a new directory repeats the paid calls for that command. The in-memory session ends with the process.

## Maintenance

This is a candidate pending a maintainer and review date. CI runs the offline tests and Ruff. Repeat both live commands after changes to the SDK, model, fixtures, or prompts. The scoring rules in `checked_memo` apply to these five documents.
