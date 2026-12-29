# Find recurring handoff patterns in agent traces

A buildability agent sends an electric vehicle order to an escalation agent. Is that handoff a sign of a bad decision? In one group of 75 simulated orders, the same handoff appeared in all 58 that failed a check. It also appeared in all 17 that passed.

Start by inspecting the decisions around the handoff. The simulation can approve reviews automatically, so a handoff to the escalation agent doesn't establish that a human reviewed the order.

In this macro evaluation, you'll group runs by how agents passed work to one another. Then you'll use saved Promptfoo grades to decide which group deserves a closer look. The example runs offline. You can also compare the local grouping with one built from OpenAI embeddings.

## Reproduce the analysis

Start at the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook) with [uv](https://docs.astral.sh/uv/) and Python 3.14. The [example](https://github.com/openai/openai-cookbook/tree/main/examples/partners/macro_evals_for_agentic_systems) includes synthetic orders, traces, and grades. After installing the dependencies, you can run the default analysis without network access or an API key.

```bash
cd examples/partners/macro_evals_for_agentic_systems
uv run --no-env-file --python 3.14 --locked python evaluate.py
```

The command prints a JSON report. Start with `runner_errors` and `population`. The distinction matters if you use these numbers in a scorecard.

| What you count | Packaged data |
| --- | ---: |
| Simulated orders | 1,000 |
| Runner errors without traces | 8 |
| Traces with saved grades | 992 |
| Orders that failed at least one saved check | 539 |
| Orders that passed every saved check | 453 |

The 539 failures describe the 992 graded traces. Track runner reliability separately. Each failing order counts once. In this dataset, 109 orders failed more than one check. The saved grades measure the simulation under its original rubric. They don't establish that every flagged order was a business error.

## Group the traces without using the answers

[The loader](https://github.com/openai/openai-cookbook/blob/main/examples/partners/macro_evals_for_agentic_systems/helpers/data_prep.py) reads each bundle directly from the ZIP file. It checks the run ID against the inventory and validates the saved grades. If you have no grades, pass `--ungraded` to ignore the label file and rank clusters by size. A `null` failure count means unknown.

For each trace, count each directed handoff. Two requests from pricing to compliance and one request in the other direction give a different pattern from three requests in one direction. Sorting the counts keeps parallel agents from creating different patterns just because they finished in a different order. This also loses sequence information. A late handoff can look identical to an early one.

The [clustering code](https://github.com/openai/openai-cookbook/blob/main/examples/partners/macro_evals_for_agentic_systems/helpers/macro_eval_pipeline.py) treats each directed handoff as a term in a document. TF-IDF gives less weight to terms that occur across many runs. HDBSCAN groups similar vectors and leaves some orders unassigned. Neither the scenario name nor the grade is a feature. All 992 traces participate, including the passing controls.

## Choose a pattern to investigate

Look at `patterns`. The report orders clusters by the number of distinct failing orders, then by size. This prioritizes the volume of failures. If you need the highest failure rate, compare each count to its group size.

Here are the first two groups from one local run. The run found 21 groups and left 97 orders unclustered, including 45 with failures. Cluster IDs and boundaries can change across installations.

| Group by rank | Failing orders | Orders in group | Failure rate |
| --- | ---: | ---: | ---: |
| First | 58 | 75 | 77% |
| Second | 52 | 57 | 91% |

The first group contains more failing orders. The second has a higher failure rate. Check `unclustered` before deciding how much of the problem either group explains.

## Compare the evidence

In `top_pattern`, start with `failed_checks`. In the first group, 51 orders failed `final_decision_quality`. Check `scenarios` to see which kinds of orders contributed. Then inspect `common_handoffs`. For a group with failures, `in_pool` counts failed runs with the handoff and `in_group` counts all runs with it. Repeated attempts in one order count once.

For the handoff from `BuildabilityValidationAgent` to `HumanEscalationAgent`, the counts were 58 and 75. That means all 17 passing orders also took that path. The handoff alone doesn't distinguish a bad decision from a good one.

Read `examples` to compare a failed run with a passing run when both exist. The script looks across the whole group for a pair from the same scenario. It breaks ties by sorting the run IDs as text, first by the failed run and then by the passing run. If no scenario has both outcomes, it compares runs from different scenarios in the group. Treat that comparison with care because the tasks differ.

Each window shows up to three handoffs before the first warning or error status event, or the final three if neither status appeared. The script ignores span events. The window describes timing. It doesn't show which event caused the failure.

Open the matching `trace_bundles/<run_id>.json` files in the archive. Compare `review_packet.recommended_action` with `review_packet.decision.decision`. Then look up each run’s `final_decision_quality` score and rationale in `data/eval_labels.jsonl`.

For example, search for the run IDs starting with `run_0099f287` and `run_25791bbb`. Both orders had a wheel and trim conflict. Both review packets recommended `request_changes`, and the simulation automatically approved both. The first decision failed with a score of 0.10. The second passed with 0.82.

How much of that difference can you see in the handoffs? From the example directory, open a Python prompt with `uv run --no-env-file --python 3.14 --locked python`. Compare the same counts the local clustering code uses, then look up the grades separately.

```python
from collections import Counter

from helpers.data_prep import DATA, index, load_traces, records

traces, _ = load_traces()
grades = index(records(DATA / "eval_labels.jsonl"))
edge = "BuildabilityValidationAgent to HumanEscalationAgent"
counts = {}
print("Run           Escalations  Score")
for prefix in ("run_0099f287", "run_25791bbb"):
    trace = next(t for t in traces if t.run_id.startswith(prefix))
    counts[prefix] = Counter(trace.handoffs)
    scores = grades[trace.run_id]["promptfoo_check_scores"]
    score = scores["final_decision_quality"]
    print(f"{prefix}  {counts[prefix][edge]:>11}  {score:.2f}")

print("Same handoff counts:", counts["run_0099f287"] == counts["run_25791bbb"])
```

```text
Run           Escalations  Score
run_0099f287            2  0.10
run_25791bbb            2  0.82
Same handoff counts: True
```

The buildability agent escalated twice in each run. That handoff adds two to the count used for clustering, but each order contributes just once to `in_group`. The two runs have identical counts across all 28 handoffs.

Would you accept either approval? Check the policy and both grading rationales. Once you have a confirmed mistake and a comparable order that followed policy, use the pair in a regression test.

## Try a different representation

Set `OPENAI_API_KEY` in your shell to opt into a paid comparison. The client disables automatic retries. If a batch fails, a new run repeats all batches and can incur additional charges. Run this from the same directory.

```bash
uv run --no-env-file --python 3.14 --locked python evaluate.py --live
```

This run sends 273 distinct descriptions of handoff counts from the bundled simulation to `text-embedding-3-small` in five batches. It sends no raw event payloads, run IDs, scenarios, or grades. The script restores all repeated orders before clustering. See [embeddings](https://developers.openai.com/api/docs/guides/embeddings) for how OpenAI represents text as vectors.

One live run used 80,704 input tokens and found 18 groups. It left 171 orders unassigned. The leading group still had 58 failing orders out of 75. That makes the local run a good starting point for this dataset. Compare the number of unassigned traces, the scenarios in the leading group, and the failures it captures. Numeric cluster IDs are local to a run. If the two methods point to different problems, inspect examples from both before prioritizing a fix.

Use `embedding_tokens` to check reported usage. See [evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices) for designing a regression suite. The [original notebook](https://github.com/openai/openai-cookbook/blob/5c77c7f651af51a26ed07eb867a2a7f0e3490140/examples/partners/macro_evals_for_agentic_systems/macro_evals_for_agentic_systems.ipynb) preserves the earlier interactive plots, broader trace documents, and graph analysis.

## Check the results

The [loader](helpers/data_prep.py) verifies the packaged archive digest and reads members in memory. The CI suite checks the entire dataset. It also tests malformed responses, missing grades, time ordering, repeated handoffs, and traces that don't fit any group. From the example directory, run the tests and check the code with Ruff.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_macro.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

Repeat the offline suite and live comparison after changing the model, dependencies, simulation, or rubric. Review any new archive and the data it would send before changing the checksum. The example deliberately supports only this synthetic fixture.

## Contributors

OpenAI and Slalom developed this example together. Contributors include [Shikhar Kwatra](https://www.linkedin.com/in/shikharkwatra/), [Will Thieme](https://www.linkedin.com/in/will-thieme-8689758b/), and [Bradley Strauss](https://www.linkedin.com/in/bradleyjstrauss/).
