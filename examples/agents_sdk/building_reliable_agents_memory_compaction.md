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
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py remember --out outputs/offline-layout
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py review --preference outputs/offline-layout/preference.json --out outputs/offline-case
```

Open `outputs/offline-case/review.json`. The open question comes first. Compare its quote with `ACME-B2-001` in [documents.json](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/evidence_review/documents.json). Internal Audit asked for confirmation. The document gives no answer. The expected value for `subsequent_review` is `unknown`.

## Save a reusable preference

Set `OPENAI_API_KEY` for a project that can use `gpt-6.3-astra` and Responses compaction. The next two commands make five paid requests in a successful run. They send synthetic feedback, evidence, and session context to OpenAI. The script disables tracing, uses `store=False` for agent responses, and exposes no shell or file tools. Keep the generated files private and remove each output directory after inspection. Use fresh paths if you rerun a command.

The reviewer wants unanswered questions at the top. Send that feedback in one request.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py remember --live --out outputs/layout
```

Inspect `outputs/layout/preference.json` before using it. Expect `{"layout": "questions_first"}`. The only other allowed value is `chronological`. The application rejects extra fields and maps each value to a fixed instruction. This keeps investigation details and free-form instructions out of reusable memory.

For workflows that need a sandbox to maintain its own memory files, see [sandbox agents](https://developers.openai.com/api/docs/guides/agents/sandboxes). In this example, the application controls all file access.

## Compact the active case

Start a separate process with the reviewed preference. The next command makes three agent calls and one compaction request.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py review --live --preference outputs/layout/preference.json --out outputs/case
```

In [evidence_review.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/evidence_review/evidence_review.py), the first call reviews the payment policy and exception note. The second adds the audit request and the approval thread. The code then forces a checkpoint in the same session.

```python
before = await session.get_items()
await session.run_compaction({"force": True})
after = await session.get_items()
```

The sample disables automatic triggers so you can observe one checkpoint on a small fixture. It checks for an encrypted compaction item before sending the remediation plan in the final turn. The SDK can retain earlier user messages. The item counts in `checkpoint` tell you about the shape of the history. Measure token usage separately when evaluating savings.

## Verify what changed

Open `outputs/case/review.json`. Look for the open question first, followed by the evidence behind the initial note, clarification, and next step. Compare the five quoted passages with the source documents.

- The exception note records verbal approval. It leaves the Finance Ops log unconfirmed.
- The approval thread identifies Legal's approval. Finance Ops approval was pending at release.
- The remediation plan calls for reconciliation. It doesn't establish whether anyone completed the later review.

The sample checks each source ID, literal quote, and the two expected statuses for this fixture. A person still needs to decide whether the text supports each assessment. The [sample README](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/evidence_review/README.md) explains how to test the checkpoint and diagnose a failed review.
