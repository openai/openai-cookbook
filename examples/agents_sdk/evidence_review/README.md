# Review evidence across a compaction checkpoint

Use the [Agents SDK session guide](https://developers.openai.com/api/docs/guides/agents/running-agents) and the [walkthrough](../building_reliable_agents_memory_compaction.md) to see what persists across turns. The application saves one layout preference for the next run. The current case uses an in-memory SQLite session and ends with a cited draft.

## Run offline

From `examples/agents_sdk/evidence_review`, use Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run installs the packages in [requirements.txt](requirements.txt). Use a fresh output directory for each command.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py remember --out outputs/offline-layout
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py review --preference outputs/offline-layout/preference.json --out outputs/offline-case
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -v
```

Inspect `outputs/offline-case/review.json`. The fixed [sample memo](example_memo.json) has five citations to [synthetic documents](documents.json). The first section is `open_question` and `checkpoint` is `null`. The tests use the real SDK runner and session with simulated model and compaction replies.

## Run live

Set `OPENAI_API_KEY` in the environment for a project with access to `gpt-6.3-astra` and the Responses compaction endpoint. The two commands below send synthetic data to OpenAI. A successful run makes five paid requests. The agent has no tools. The application writes files locally, disables tracing, and requests `store=False` on agent calls. Keep the outputs private. Remove the directories you created when you finish.

First classify the reviewer's feedback in one model call.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py remember --live --out outputs/layout
```

Check `outputs/layout/preference.json`. Expect the single field `layout` with value `questions_first`. Choose `chronological` instead to put the policy first. The preference cannot carry case evidence. The application reads it in a separate process and supplies a fixed instruction for that layout.

Now review three batches in order. [evidence_review.py](evidence_review.py) calls the agent once per batch and compacts the session between batches two and three.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evidence_review.py review --live --preference outputs/layout/preference.json --out outputs/case
```

Inspect `outputs/case/review.json`. Confirm a checkpoint, five source IDs with exact quotations, a pending Finance Ops approval at release, and an unknown subsequent review. The file stays marked `review_required` because a quote can match and still support a different conclusion.

If the run fails, check API permissions, the input layout and the sample documents. The script stops when compaction lacks an encrypted checkpoint or a fixture check fails. It leaves no approved memo. A retry in a new directory repeats the paid calls for that command. The in-memory session ends with the process.

## Maintenance

This is a candidate pending a maintainer and review date. CI runs the offline tests and Ruff. Repeat both live commands after changes to the SDK, model, fixtures, or prompts. The scoring rules in `checked_memo` apply to these five documents.
