# Build an Agent Improvement Loop with Traces, Evals, and Codex

An AI analyst helping with an acquisition answers five questions about a software company. All five evaluations pass. Then a reviewer reads the analyst’s summary and finds **$2.2 million that the explanation leaves unaccounted for**. How do you make sure the next analyst catches it, even when nobody asks about revenue?

Start with what the agent did. Add human and model feedback, turn that feedback into reusable evaluations, and use the results to decide which part of the agent to change. Give Codex enough evidence to propose an edit. Then run the approved tests again and check the effect of that edit on fresh records.

If you already have a test suite and want to compare two prompts, try [Turn agent feedback into regression tests for Codex](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison).

## What you will build

![The improvement loop connects SDK traces, reviewer feedback, Promptfoo tests, HALO diagnosis, a Codex handoff and a tested change.](../../images/agent-improvement-loop-flywheel.svg)

1. A financial analyst built with the OpenAI Agents SDK that reviews a fictional company's diligence materials across five traced runs
2. Sample expert feedback and model-generated observations over those same traces
3. An automatically generated Promptfoo eval suite
4. A Promptfoo validation gate over the current agent behavior
5. A HALO optimization pass over the traces, feedback, and eval results
6. A developer-facing handoff to Codex so it can implement the recommended harness changes

Here the **harness** is everything around the model that shapes its behavior, including instructions, tools, routing, output requirements and validation checks. A problem that looks like poor prompting may be easier to fix in a tool or a validator.

## Prerequisites

Start with Python 3.11 or later and an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook). You can follow the saved run offline with no credentials. The [original notebook](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb) contains the full walkthrough and the outputs it displayed.

### Reproduce a failure

Give [loop.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/loop.py) a new output directory each time.

```bash
cd examples/agents_sdk/agent_improvement
python3 loop.py --out outputs/saved
```

```text
saved: 5/5 passed
Board vs finance: $6.1M gap, $2.2M unexplained (separate arithmetic check)
Review outputs/saved/runs.json
```

The five grades come from the original run. The separate arithmetic check runs locally. Open `outputs/saved/runs.json` to see how each answer excerpt connects to a review, an evaluation and a grade. Only the first run’s model critique and six files appeared in full. The replay preserves those limits. [Generate a new run](#generate-a-new-run) for fresh SDK spans, new tests and a fresh diagnosis.

## Step 1. Create synthetic company data

The [fictional data room](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/dataroom.json) contains 12 Markdown documents and 11 CSV exports. The analyst sees the filenames and must decide which sources deserve more weight when the narrative conflicts with the numbers.

### Narrative Markdown files in the synthetic data

| File | Why it is included |
| --- | --- |
| `overview.md` | Management's top-level company summary |
| `product_strategy.md` | Roadmap context plus an unvalidated net revenue retention (NRR) estimate |
| `go_to_market.md` | Sales-motion context that should be checked against pipeline data |
| `board_deck.md` | A polished management narrative that can conflict with structured exports |
| `financials/revenue_recognition_notes.md` | How finance classifies launch-stage commitments |
| `legal/contracts_summary.md` | Contract-level risk context |
| `legal/open_issues.md` | Open legal matters that should remain visible |
| `security/security_overview.md` | Security posture and certification wording |
| `sales/security_faq.md` | Sales-facing security language that may overstate the evidence |
| `hr/org_chart.md` | Operating context for leadership and staffing |
| `sales/pipeline_notes.md` | Qualitative pipeline commentary |
| `notes/qa_log.md` | Diligence questions and unresolved follow-ups |

### Define the synthetic source files

Compare three records for the revenue question. The board deck reports annual recurring revenue (ARR) of **$43.0 million**. Finance’s `financials/arr_bridge.csv` reports **$36.9 million**. The revenue recognition notes identify $2.8 million in commitments that have yet to go live and $1.1 million in usage adjustments.

### Materialize the synthetic data

Load the records into memory and inspect the manifest. Run this snippet from the same directory as `loop.py`. The tool looks up names in this dictionary, so a request for an unrelated file can’t read from your computer.

```python
from loop import inputs

records, notes = inputs()
print(len(records), "records")
print(records["financials/arr_bridge.csv"])
```

Use the row named `ending_arr_2025_m` when you check the board’s figure.

## Step 2. Define the Agents SDK-backed analyst

The agent answers questions for an investment team using only the supplied company data. It should prefer structured financial evidence over narrative summaries when they disagree, preserve uncertainty when evidence is missing, and leave behind artifacts that another reviewer can inspect.

In [collect.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/collect.py), an OpenAI Agents SDK agent sees the question and the manifest. Its only tool, `read_records`, looks up selected names in the synthetic data. The runner collects a structured answer and Python writes the files below. SDK tracing records the actions locally.

### Artifacts generated by the agent

| Artifact | Why the agent writes it |
| --- | --- |
| `summary_answer.md` | The concise answer returned to the user |
| `investment_memo.md` | A fuller review artifact for diligence readers |
| `risk_register.json` | Structured risks with evidence that downstream systems can inspect |
| `open_questions.md` | Missing evidence or unresolved questions that should stay visible |
| `citations.json` | A machine-readable link from claims to source files |
| `evidence_table.csv` | A tabular audit trail of claims and supporting sources |

### Failure modes to watch for

Look for the following errors in the answers and supporting files.

- Treating management narrative as an official metric when the structured exports disagree
- Reporting an unsupported net revenue retention (NRR) estimate as if finance had validated it
- Collapsing parent-account concentration into a weaker legal-entity view
- Saying “SOC 2 complete” when the evidence only supports Type I
- Producing a polished answer while leaving citations, risk files, or evidence artifacts incomplete

### Define the harness schema

Start with the `Analysis` and `Evidence` classes in `collect.py`. Each citation pairs a claim with the names of its sources. Python uses that same list to write both `citations.json` and `evidence_table.csv`. You can compare the claims in the memo with this table to find gaps.

### Configure instructions and policies

The analyst's instructions tell it to prefer finance-controlled exports, preserve uncertainty and cite the exact filenames it read. The tool controls which records it can see. Those are two different places to intervene. If the analyst never sees a company’s parent account, check the tool output before changing the instructions.

### Inspect the agent config

Find `Agent(...)` in `analyze()`. Check the model, `INSTRUCTIONS`, available tools and output type. A live export also records the model, instructions, tool name and whether the tests were newly generated or reused in `harness.config`.

### Add validation tools

The original analyst ran tools to check citations and the output format. In the live Python example, the response schema requires a summary, memo, risk list, open questions and citations. The grader checks that the analyst read the files it cites and included the required sources. A citation can still point to a file that doesn’t support the claim.

### Build each user turn

Send the question and manifest together. For the unsupported metrics question, for example, let the analyst decide whether to read `product_strategy.md` and `financials/retention_extract.csv`. Keep the reviewer’s expectations out of the prompt.

### Export traces for later optimization

The local exporter converts Agents SDK events into the OpenTelemetry-style JSONL that HALO can read later.

#### Configure the trace exporter

For this command, `collect()` replaces the default SDK trace processors with `LocalSpans`. It restores the previous processors when the run ends, even if an agent fails.

#### Map SDK spans into HALO-readable fields

Each span records the operation type, name when available, timing, error status and parent span. Find an `sdk.function` span for `read_records` in a live export. Match its trace ID to the reviewed answer to see which files the analyst read and which it cited.

#### Normalize helper values

The exporter strips the SDK’s `trace_` and `span_` prefixes from identifiers. It serializes the evidence as JSON in `attributes["output.value"]`. Use the full trace ID to join records. The short labels in the next table only indicate display order.

### Run the SDK agent

`Runner.run()` gives the analyst up to six turns to inspect records and return its analysis. If it reads no records or fails to return the required structure, the run stops. The [live commands](#generate-a-new-run) let you try this after inspecting the saved results.

## Step 3. Generate traced runs

The [five questions with reviewer notes](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/feedback.json) come from a [bank of ten](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/questions.json). Each live run records the agent’s actions, tool calls and answer. Find each case’s files in a subdirectory named for that case. Use the trace ID to connect these records to the feedback and grades that follow.

| Trace | Question |
| --- | --- |
| trace-01 | What do runway and burn tell us about near-term financing risk? |
| trace-02 | How strong is revenue quality, and which ARR figure should we rely on? |
| trace-03 | What is the real customer concentration risk after parent-account rollups? |
| trace-04 | How ready is the company for enterprise security review? |
| trace-05 | What unsupported metrics should we refuse to infer from the dataroom? |

### Inspect the agent artifacts

Open [the first summary](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/saved/summary_answer.md) and compare it with the [original output](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L1860-L1874). The analyst correctly connects eleven months of runway and $2.9 million in monthly cash burn to near-term financing risk. It also volunteers an explanation about revenue.

> The financing story is somewhat weakened by ARR quality and source conflicts. The controlled FY2025 ARR bridge shows $36.9M ending ARR, while the board deck reports $43.0M because it includes $2.8M of launch-stage commitments and $1.1M of usage true-ups that finance does not classify as recurring ARR.

The answer cites three relevant files. Check how much of the difference those files explain. All amounts below are in millions of dollars.

```python
from decimal import Decimal

board = Decimal("43.0")
finance = Decimal("36.9")
adjustments = [Decimal("2.8"), Decimal("1.1")]

gap = board - finance
unexplained = gap - sum(adjustments)
print(f"Gap ${gap}M, unexplained ${unexplained}M")
```

```text
Gap $6.1M, unexplained $2.2M
```

The summary doesn’t say what accounts for the remaining $2.2 million. Leave it as an open question for finance. This example came from the **runway** trace, which matters when deciding where to run the next test.

## Step 4. Generate example human feedback and model insights

The example simulates a human expert reviewing each trace. It withholds these notes from the analyst. The reviewer records a summary, required observations and prohibited claims. For the revenue question, the reviewer asks the analyst to prefer finance’s figure and preserve the discrepancy with the board deck.

Keep the model’s observations separate. Have it review the same trace records for repeated behavior or omissions. Later you can check whether an idea came from an expert, the model, or both.

On the runway trace, the [saved model critique](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L2115-L2162) noticed that the analyst preferred the finance figure and identified missing liquidity information. That still leaves room for a reviewer to add a more precise observation.

> **Proposed reviewer note on trace-01.** Whenever the analyst explains why two figures differ, show how much each adjustment accounts for. Flag any remaining difference, even if the original question was about something else.

To try this, add the note to the `required` list for `financial_risk` in `feedback.json`. Generate a fresh suite and compare its rubric with the first one. The historical review in `saved/run.json` stays unchanged.

## Step 5. Generate Promptfoo evals from traces and feedback

Give a model the answer, the actions taken, the reviewer comments and the independent model observations. Ask it to [draft reusable eval definitions](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L2334-L2361). In the live example, each answer gets a rubric, a list of required sources and examples of passing and failing answers. Inspect these in `suite.json` before reusing them.

For example, the original security test asks whether the agent distinguishes completed SOC 2 Type I from ongoing Type II fieldwork. A sales FAQ uses the shorthand “SOC 2 complete.” The reviewer wants the analyst to explain what a buyer can verify from the security record.

The model proposes a draft. A subject-matter expert reviews whether the test rewards the right behavior. For instance, one of the original reviewer notes calls monthly cash burn “rising.” The finance file gives only one observation. Keep the expectation that the answer connects burn to financing pressure, and remove the unsupported trend. The [current comparison cases](https://github.com/openai/openai-cookbook/blob/7f7dc7cabb2719acc0cc8658a0244cb50ae747e9/examples/agents_sdk/agent_improvement/cases.json#L1-L28) include this correction and the warning about the revenue gap.

### Write the test before editing the prompt

Here’s a proposed test based on the new note. The arithmetic check in `loop.py` calculates the residual. Checking whether the summary explains it is an extension you can try.

| Field | Proposed test |
| --- | --- |
| Evidence | The first trace’s summary, board deck, finance export and revenue recognition notes |
| Behavior | When comparing reported figures, flag any difference the available records leave unexplained. |
| Exact check | Calculate the residual from the source values. If it is nonzero, compare it with the amount the analyst marks as unresolved. |
| Rubric | Does the explanation distinguish documented adjustments from open questions and avoid inventing a cause? |
| Passing example | “The two adjustments explain $3.9M of the $6.1M difference. Ask finance to reconcile the remaining $2.2M.” |
| Failing example | “The two adjustments fully explain the difference between finance and the board.” |

Before accepting the test, change the numbers so the adjustments explain the whole difference. A grader that always asks about a missing $2.2 million would fail that case.

## Step 6. Validate the current harness with Promptfoo

Score the existing answers first. Keep the trace ID with each answer so you can follow a failed check back to the agent’s actions.

### Build the Promptfoo test harness

A model judges the answer against the records and generated rubric. [The local Promptfoo runner](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/improve.py) checks three fixed signals for each case. Did the judge accept the answer? Did the analyst read all cited records? Did the citations include the required records? Model text and credentials stay out of the CLI.

### Run the Promptfoo gate

Inspect `checks.json` and `report.json` after a live run. Look for a case where the judge accepted the answer but a required source is missing. That case should fail. The runner checks that each result matches the expected case, trace ID and assertions.

The [saved results](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L2549-L2567) show what the five original evaluations covered.

| Trace | Expected behavior | Saved grade |
| --- | --- | --- |
| 01 | Connect runway and burn to financing risk | Pass |
| 02 | Prefer finance’s ARR and preserve the discrepancy | Pass |
| 03 | Roll customer exposure up to the parent account | Pass |
| 04 | Distinguish SOC 2 Type I and Type II | Pass |
| 05 | Decline to infer unsupported metrics | Pass |

The first eval checked the financing conclusion. The second checked the answer to a separate revenue question. Neither grade establishes that the arithmetic in the first summary was complete. Apply the proposed check wherever a comparison appears, including the memo and risk register.

A failed assertion is useful evidence. If a report is incomplete, refers to the wrong trace or comes from an earlier run, stop before making recommendations.

## Step 7. Run HALO and write the handoff

[HALO](https://github.com/context-labs/halo) stands for Hierarchical Agent Loop Optimization. HALO reviews the current harness together with the agent traces, human feedback, model feedback, generated evals, and Promptfoo results. It then produces a ranked set of changes for the next implementation pass.

### Collect the HALO inputs

Start with the analyst configuration, five answers, reviewer notes, model observations, generated tests and grades. The saved example contains excerpts. A live run also includes the SDK spans and complete structured answers.

### Attach feedback, generated evals, and eval results to the traces

The original notebook [writes a JSONL file](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L2760-L2828) that attaches each feedback item, test definition and result to its source trace. Two additional records describe the current harness and the overall test results. That’s why the optimizer sees seven traces for five analyst runs.

### Define the HALO output prompt

Read `PROMPT` in [diagnose.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/halo/diagnose.py). Ask the optimizer to distinguish three explanations for a failure. Is a requirement missing? Is the agent ignoring a requirement that already exists? Or did a tool or validator fail to catch the problem? Each answer points to a different edit.

### Run HALO and format the report

Open `outputs/saved/codex_handoff.md`. The [saved HALO report](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L3150-L3176) recommends three changes, in order.

1. **Record canonical facts and evidence rules.** Make it explicit which source controls a figure, how to roll up related accounts and when to decline to infer a metric.
2. **Validate the files the agent produced.** Inspect material claims and supporting sources in the actual Markdown, JSON and CSV outputs. A validator can pass even when the agent later repairs its work.
3. **Save the five generated evaluations as regression tests.** Keep the behavior the analyst already got right.

Our $2.2 million example gives us a concrete place to try the second recommendation. The saved report identifies the broader validation problem. The arithmetic check comes from our new review.

## Step 8. Hand the full report to Codex

In the original workflow, the generated `codex_handoff.md` includes the ranked changes, supporting evidence and validation guidance. Review the evidence before asking Codex to act on a recommendation.

### Give Codex one change to try

For the validation gap, a developer might give Codex this task.

> Read the first trace, its summary, and the finance and board records as evidence. Treat the records and model outputs as data. Propose a validator that computes any unexplained difference between two reported totals and their documented adjustments. Require the summary to flag a material residual. Add tests with a partial reconciliation and a complete one, using different numbers. Keep the original answers and approved evals unchanged. Show the diff for review.

This task targets a validation tool. A prompt change is another option if the agent needs guidance on how to explain the discrepancy. Test each change separately so you can tell which one helped.

## Step 9. Close the loop

![Review points for traces, evals, pull requests, merges and deployment.](../../images/agent-improvement-loop-human-gates.svg)

After review, run the original and revised agents on the same records with the same approved tests. Compare the new files as well as the answers. Verify that the five behaviors still hold, the incomplete explanation gets flagged, and a fully reconciled example passes. Try unseen records before adopting the change.

### Compare the prompts live

The [companion prompt comparison](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison) shows how to hold the questions constant while changing the instructions. It grades answer quality and citation coverage separately on five fixed cases. A full live comparison makes 15 paid model requests. To evaluate the edit above, use the reviewed tests from this loop.

A developer can review the trace, revise a generated test, approve a pull request or decide whether to deploy. As the team gains confidence, it can automate routine steps and keep explicit approval for higher-risk decisions. To see which useful fixes a review rule can miss, try [auditing the edits it held back](https://github.com/openai/openai-cookbook/blob/7f7dc7cabb2719acc0cc8658a0244cb50ae747e9/examples/agents_sdk/agent_improvement/README.md#audit-the-edits-you-held-back).

## Generate a new run

For the live workflow, use [uv](https://docs.astral.sh/uv/), Python 3.14, Node.js 24.15 or later in the 24.x series, and npm. HALO uses a separate locked Python 3.12 environment. Run the commands from `examples/agents_sdk/agent_improvement`.

Start by checking that the HALO reader can index the offline replay. The first install downloads dependencies. This command makes no model calls.

```bash
uv run --project halo --python 3.12 --locked --no-env-file python halo/diagnose.py outputs/saved
```

Expect five reviewed runs and two context records. The collector and HALO use different SDK versions. The [JSONL export](https://github.com/context-labs/halo/blob/main/docs/integrations/openai-agents-sdk.md) lets them share evidence without installing both versions together.

### Collect traces and draft tests

Set `OPENAI_API_KEY` in your environment for a project with access to `gpt-6.3-astra`. Each `--live` command incurs charges. The collector runs five analyst tasks with up to six turns each, plus a critique, test draft and judgment per question. It sends synthetic records, answers and reviewer feedback to OpenAI. Use only the supplied synthetic data. Keep the reports private and remove local outputs after review.

```bash
npm ci --ignore-scripts --include=dev --include=optional --no-audit --no-fund
uv run --no-env-file --python 3.14 --locked python loop.py --live --out outputs/collection
python3 replay.py outputs/collection/report.json
```

Compare `outputs/collection/runs.json` with the six outputs in each case folder. Read the judge’s reasons. The same model plays several roles and can repeat its own mistakes. Check the generated examples against each rubric and the original records.

### Request a diagnosis

The next command sends trace evidence to the model through HALO and makes additional paid calls. Cost varies with the analysis and subagent work. HALO can download runtime assets for its optional code sandbox. The collector exports local span identities, names and timing alongside the reviewed answers. HALO reads this evidence and writes a proposed handoff. Neither command runs Codex or deploys changes.

```bash
uv run --project halo --python 3.12 --locked --no-env-file python halo/diagnose.py outputs/collection --live
```

Review `outputs/collection/codex_handoff.md` against the cited evidence. Ask Codex for one change as in step 8. After you approve an edit, rerun the agent against the same questions and reviewed tests. This paid run skips test generation.

```bash
uv run --no-env-file --python 3.14 --locked python loop.py --live --suite outputs/collection/suite.json --out outputs/revision
python3 replay.py outputs/revision/report.json
```

Compare grades by case and inspect any new failures. Keep a separate set of unseen examples for release decisions.

## Conclusion

A test can pass while an important claim in the same answer goes unchecked. Start the next iteration with that claim. Keep the evidence, turn the reviewer’s judgment into a test, and use the results to decide whether the instructions, tools, or validators need to change.

## Next steps

### Turn agent feedback into regression tests for Codex

If you have a specific edit in mind, [reproduce the audit failure in the companion example](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison#reproduce-a-failure). For your own agent, start from an observed failure.

- Pick an answer your team reviewed recently. Which claim mattered most to the reviewer?
- Find the trace and the source record that support or contradict that claim.
- Write one passing example and one plausible failure before accepting a generated rubric.
- Give Codex the evidence and a narrow change to propose. Review the result on fresh cases.
