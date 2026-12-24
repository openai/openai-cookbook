# Repair three stale Python examples with Codex

Use [Codex in non-interactive mode](https://developers.openai.com/codex/non-interactive-mode) to select one reviewed edit at a time. Check which examples pass, which need another edit, and why. The [walkthrough](../Build_iterative_repair_loops_with_Codex.md) explains how the feedback loop works.

## Test offline

From the root of a Cookbook checkout, use Python 3.14. The example needs only the standard library. Keep the [three input fixtures](../data/docs) in place. They contain obsolete examples on purpose. Read them as data and skip installing Jupyter.

```bash
python3 examples/codex/test_iterative_repair.py -v
```

The tests script the decisions and run the local Python checks. A successful run ends in `OK`. You don't need an API key or the CLI for this step.

## Run with Codex

Use a trusted [Codex CLI](https://developers.openai.com/codex/cli) on your `PATH`. We tested CLI `0.180.0-alpha.5` on macOS with access to `gpt-6.3-astra`. Set `CODEX_API_KEY` in your environment, or use `OPENAI_API_KEY` if the first variable is unset. Keep keys out of command arguments and source control.

The live command sends public example code, findings and local check results to Codex. Expect API charges for up to 12 CLI invocations. A single invocation can use multiple API requests. The command writes scripts and records to a new local directory. Keep the records private and delete that directory when you're done. Choose a fresh path for another run.

```bash
python3 examples/codex/iterative_repair/repair.py --live --out repair-results
```

A run that picks the right edits on each pass prints the following progress.

```text
Pass 1: 1/3 passed
Pass 2: 2/3 passed
Pass 3: 3/3 passed
```

Open `repair-results/knowledge_retrieval/pass-3/record.json`. Look for `"passed": true`, an empty `remaining` list and the summary of the paper on PPO. Compare the adjacent `example.py` with earlier passes. The files show local examples of API shapes. They don't contact Qdrant, create evaluations, or request embeddings.

## Investigate an unfinished case

- For a missing answer, check the CLI version, model access and key. Use a fresh output directory after fixing the problem.
- If the runner reports a changed fixture, compare the file with the committed version. Review every cell before changing a digest in [cases.py](cases.py).
- If the final judge requests another repair or three passes run out, inspect the last saved record and edit the reviewed operations. [repair.py](repair.py) exits unsuccessfully so the caller can distinguish a handoff from a pass.

The runner sends only named edits to its local patching code. It checks fixture hashes and runs the resulting Python with an empty environment. Python's isolated mode still allows file and network access. Use only the bundled inputs and trusted operations. For arbitrary code, use a separate sandbox with resource and network limits.

The sample awaits a maintainer and a review date. Repeat the offline and paid checks when the CLI, model, edit menu or input fixtures change.
