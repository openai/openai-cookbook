# Macro evaluations for agent traces

Find repeated handoffs in 992 synthetic order traces, count orders that failed at least one check per group, and review an example with a passing control when available. Read the [walkthrough](macro_evals_for_agentic_systems.md) and the [evaluation guide](https://developers.openai.com/api/docs/guides/evaluation-best-practices).

## Run locally

From the repository root, use [uv](https://docs.astral.sh/uv/) with Python 3.14.

```bash
cd examples/partners/macro_evals_for_agentic_systems
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evaluate.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_macro.py -v
```

The first command prints JSON. Expect 8 runner errors, 992 graded traces, 539 orders with at least one failed check, and 273 distinct handoff signatures. Add `--ungraded` to ignore the saved labels. The report then ranks groups by volume and marks failure counts as `null`. Neither mode needs an API key.

The [loader](helpers/data_prep.py) verifies the packaged archive digest and reads members in memory. The CI suite checks the entire dataset. It also tests malformed responses, missing grades, time ordering, repeated handoffs, and traces that don't fit any group. To reproduce lint and format checks, run these commands from this directory.

```bash
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

## Compare live embeddings

Set `OPENAI_API_KEY` in your shell and run the following command from this directory. It makes five billable requests for the packaged data. The client disables automatic retries. If a batch fails, the script stops. A new run repeats all batches and may incur additional charges.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evaluate.py --live
```

Only the counts and directed agent names from the verified synthetic archive become embedding inputs. The archive stays local. The [analysis](helpers/macro_eval_pipeline.py) restores duplicate signatures before clustering. Compare `population` and `unclustered` in both reports. All groups plus unassigned traces should account for every order with a trace. Use `embedding_tokens` to check reported usage. Cluster numbers and boundaries may differ.

## Maintenance

This candidate needs an agreed maintainer and review date before landing. Repeat the offline suite and live comparison after changing the model, dependencies, simulation, or rubric. Review any new archive and the data it would send before changing the checksum. The example deliberately supports only this synthetic fixture.

The [original notebook](https://github.com/openai/openai-cookbook/blob/5c77c7f651af51a26ed07eb867a2a7f0e3490140/examples/partners/macro_evals_for_agentic_systems/macro_evals_for_agentic_systems.ipynb) preserves the earlier visualizations and graph workflow. The current example focuses on handoffs. It reads saved Promptfoo checks without rerunning the simulation or the graders.
