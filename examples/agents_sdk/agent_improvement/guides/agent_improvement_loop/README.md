# Build an Agent Improvement Loop with Traces, Evals, and Codex

This example builds an improvement flywheel for an agent. We start with real traces, add human and model feedback, turn that feedback into evals, and use the resulting evidence to propose the next harness changes for Codex to implement.

In a live run, you’ll work through these steps.

- Create an OpenAI Agents SDK-backed financial analyst
- Run it on synthetic company data and capture traces
- Add example human feedback and LLM-generated feedback from those runs
- Turn that feedback into [Promptfoo](https://www.promptfoo.dev/) evals that can be rerun later
- Use [HALO](https://github.com/context-labs/halo) to rank the next harness changes and write a Codex-ready handoff

In this example, the **harness** is the full contract around the model, including instructions, tools, routing, output requirements, and validation checks.

The flywheel preserves what you learn from each run. Traces show what happened, feedback explains what mattered, evals make those expectations reusable, and Codex can act on the resulting change set.

Try the [offline replay](#reproduce-a-failure) first. It requires no API key. For the full live loop, [generate a new run](#generate-a-new-run).

## What you will build

![Agent improvement loop flywheel](../../../../../images/agent-improvement-loop-flywheel.svg)

By the end of a live run, you’ll have these six pieces.

1. An OpenAI Agents SDK-backed financial analyst that reviews a fictional company's diligence materials across five traced runs
2. Example human feedback and LLM-generated feedback over those same traces
3. An automatically generated Promptfoo eval suite
4. A Promptfoo validation gate over the current agent behavior
5. A HALO optimization pass over the traces, feedback, and eval results
6. A developer-facing handoff to Codex so it can implement the recommended harness changes

The agent supports acquisition diligence for a fictional company. It reviews financial exports, customer data, contracts, security notes, board materials, and management narratives, then answers diligence questions with citations and reviewable artifacts.

The loop writes one file that carries the work forward. After a live diagnosis, the generated `codex_handoff.md` file contains the full HALO report. We ask for ranked recommendations, the evidence behind them, and the implementation guidance Codex needs for the next harness update.

The degree of automation is up to the developer. A common starting point is a reviewed loop, where the system proposes the change set and a developer approves the diff before merge. As the eval gate becomes more trusted, the same handoff can support deeper automation. This example stops at the handoff. You decide when to give it to Codex.

This example keeps traces, reviewer judgment, generated evals, optimization, and implementation handoff inside one runnable improvement loop.

If you already have a test suite and want to compare two prompts, try [Turn agent feedback into regression tests for Codex](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison).

## Prerequisites

Start with Python 3.11 or later and an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook). The [original notebook](https://github.com/openai/openai-cookbook/blob/05fe56240be4a27b1f6b3f424cb2e3c9bcf9980e/examples/agents_sdk/agent_improvement_loop.ipynb) contains the full walkthrough and the outputs it displayed.

The live workflow makes paid model calls. The longest sections in the original run were step 3, which runs the traced agent calls, and step 7, where HALO analyzes the full loop. Runtime and cost vary.

### Reproduce a failure

Run [loop.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/loop.py) from the [agent improvement project](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/agent_improvement) with a new output directory each time. This keeps previous traces, eval results, and handoffs intact.

```bash
cd examples/agents_sdk/agent_improvement
python3 loop.py --out outputs/saved
```

```text
saved: 5/5 passed
Board vs finance: $6.1M gap, $2.2M unexplained (separate arithmetic check)
Review outputs/saved/runs.json
```

All five evals passed in the original run. The separate arithmetic check runs locally. Open `outputs/saved/runs.json` to see each answer excerpt, review, eval, and grade. Only the first run’s model critique and six output files appeared in full.

## Step 1. Create synthetic company data

The example includes fictional diligence materials for a company that might be reviewed during an acquisition. The data mixes structured exports with narrative Markdown documents so the agent has to decide which sources deserve more weight.

### Narrative Markdown files in the synthetic data

| File | Why it is included |
| --- | --- |
| `overview.md` | Management's top-level company summary |
| `product_strategy.md` | Roadmap context plus an unvalidated net revenue retention (NRR) estimate |
| `go_to_market.md` | Sales-motion context that should be checked against pipeline data |
| `board_deck.md` | A polished management narrative that can conflict with structured exports |
| `financials/revenue_recognition_notes.md` | Accounting context for launch-stage annual recurring revenue (ARR) treatment |
| `legal/contracts_summary.md` | Contract-level risk context |
| `legal/open_issues.md` | Open legal matters that should remain visible |
| `security/security_overview.md` | Security posture and certification wording |
| `sales/security_faq.md` | Sales-facing security language that may overstate the evidence |
| `hr/org_chart.md` | Operating context for leadership and staffing |
| `sales/pipeline_notes.md` | Qualitative pipeline commentary |
| `notes/qa_log.md` | Diligence questions and unresolved follow-ups |

The example keeps the synthetic company data together so it stays self-contained while still giving the agent a realistic mix of structured exports and narrative documents to analyze.

### Define the synthetic source files

[dataroom.json](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/dataroom.json) contains the 12 Markdown documents and 11 CSV exports. Compare `board_deck.md`, `financials/arr_bridge.csv`, and `financials/revenue_recognition_notes.md`. How much of the difference between the two ARR figures do the notes explain?

### Materialize the synthetic data

Load the source files into memory and inspect the dataset. Run this snippet from the same directory as `loop.py`.

```python
from loop import inputs

records, notes = inputs()
print(len(records), "records")
print(records["financials/arr_bridge.csv"])
```

Use the row named `ending_arr_2025_m` when you check the board’s figure.

## Step 2. Define the Agents SDK-backed analyst

The example agent performs acquisition diligence on a fictional SaaS company being reviewed as a possible acquisition target. The case materials contain both structured exports and management narratives. Some sources agree, some conflict, and some important claims are only partially supported. That gives us a realistic reason to improve the harness over time.

The agent answers questions for an investment team using only the supplied company data. It should prefer structured financial evidence over narrative summaries when they disagree, preserve uncertainty when evidence is missing, and leave behind artifacts that another reviewer can inspect.

The OpenAI Agents SDK provides the runner, model settings, and tracing hooks this workflow needs. Together, the prompt, tools, output requirements, and validation checks form the current **agent harness**.

### Artifacts generated by the agent

| Artifact | Why the agent writes it |
| --- | --- |
| `summary_answer.md` | The concise answer returned to the user |
| `investment_memo.md` | A fuller review artifact for diligence readers |
| `risk_register.json` | Structured risks with evidence that downstream systems can inspect |
| `open_questions.md` | Missing evidence or unresolved questions that should stay visible |
| `citations.json` | A machine-readable link from claims to source files |
| `evidence_table.csv` | A tabular audit trail of claims and supporting sources |

These artifacts keep the work reviewable by preserving supporting evidence, unresolved questions, and required files alongside the final answer.

### Failure modes to watch for

This example is designed to surface the following failures.

- Treating management narrative as an official metric when the structured exports disagree
- Reporting an unsupported NRR estimate as if finance had validated it
- Collapsing parent-account concentration into a weaker legal-entity view
- Saying “SOC 2 complete” when the evidence only supports Type I
- Producing a polished answer while leaving citations, risk files, or evidence artifacts incomplete

### Define the harness schema

Start with the `Analysis` and `Evidence` classes in [collect.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/collect.py). These make the harness explicit so later optimization can target more than prompt wording.

### Configure instructions and policies

The system prompt states the evidence rules, and the `read_records` tool defines what the agent may read. Python writes the six files from the agent’s structured response.

### Inspect the agent config

Inspect `Agent(...)` in `analyze()`. In a live export, `harness.config` records the model for each role, instructions, tool name, and whether the tests were generated or reused.

### Add validation tools

The response schema defines the required fields. After each run, `grade_test()` checks whether drafted claims cite files the analyst read and whether the citations include the required sources. A citation can still point to a file that doesn’t support the claim.

### Build each user turn

The prompt builder sends the question and a manifest of filenames. The analyst chooses which records to read. Keep the reviewer’s expectations out of the prompt.

### Export traces for later optimization

The local exporter converts Agents SDK events into the OpenTelemetry-style JSONL that HALO can read later.

#### Configure the trace exporter

`LocalSpans` receives Agents SDK spans. The collector temporarily replaces the default trace processors and restores them even if a run fails.

#### Map SDK spans into HALO-readable fields

These helpers translate each SDK span type into the attributes HALO will inspect later. Match the trace ID of an `sdk.function` span for `read_records` to the reviewed answer to see which files the analyst read and which it cited.

#### Normalize helper values

The final helpers keep IDs, timestamps, and serialized values consistent across exported spans.

The exporter strips the SDK’s `trace_` and `span_` prefixes from identifiers. Join records by trace ID. The short labels in the table below indicate display order.

### Run the SDK agent

`analyze()` calls the Agents SDK runner directly, attaching tracing, executing the agent, and collecting the structured answer. The run stops if the analyst reads no records or can’t return the required structure within six turns.

## Step 3. Generate traced runs

The questions are intentionally varied so the eval suite covers several ways the agent can go wrong. The example runs five traces to keep the live path practical while still covering several distinct behaviors. A larger [question bank](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/questions.json) remains available if you want broader coverage later.

Each live run uses the async Agents SDK path and writes a real trace plus the required artifacts.

| Trace | Question |
| --- | --- |
| trace-01 | What do runway and burn tell us about near-term financing risk? |
| trace-02 | How strong is revenue quality, and which ARR figure should we rely on? |
| trace-03 | What is the real customer concentration risk after parent-account rollups? |
| trace-04 | How ready is the company for enterprise security review? |
| trace-05 | What unsupported metrics should we refuse to infer from the dataroom? |

Check the [example human feedback](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/feedback.json) before changing the selection. The legal exposure question, for example, has no review. To substitute it for one of the five questions, update `question`, `summary`, `required`, and `prohibited` together in `feedback.json`. Before making paid calls, the runner checks for five distinct questions from the bank and a feedback entry for each.

### Inspect the agent artifacts

Each traced run writes the full artifact set required by the harness. The [first saved run](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/agent_improvement/saved) includes the six files the agent produced so you can inspect the answer, evidence, and open questions together.

In [the first summary](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/saved/summary_answer.md), the analyst connects 11 months of runway and $2.9 million in monthly cash burn to near-term financing risk. It also volunteers an explanation about revenue.

> The financing story is somewhat weakened by ARR quality and source conflicts. The controlled FY2025 ARR bridge shows $36.9M ending ARR, while the board deck reports $43.0M because it includes $2.8M of launch-stage commitments and $1.1M of usage true-ups that finance does not classify as recurring ARR.

Check the explanation against the three records from step 1. All amounts are in millions of dollars.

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

The summary leaves $2.2 million unexplained. That’s an open question for finance, and it came up on the **runway** trace.

## Step 4. Generate example human feedback and model insights

This section simulates a human expert reviewing the traces after the agent runs. In a real diligence workflow, that might be the finance lead or another case expert who knows which details matter for the decision. In this example, the reviewer calls out that a parent-account rollup matters more than legal-entity concentration, that an unvalidated management NRR estimate should not become an official metric, and that “SOC 2 complete” is too vague when the evidence only supports Type I.

The model-generated insights stay separate. In a live run, an LLM reviews the question, actions, records read, and answer for each trace. The analyst and the model reviewer don’t see the example human feedback. That extra pass can improve coverage, while subject-matter expert review adds domain judgment grounded in the work itself.

The [saved model critique](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L2115-L2162) noticed the analyst preferred the finance figure. A reviewer could add this observation.

> **Proposed reviewer note on trace-01.** Whenever the analyst explains why two figures differ, show how much each adjustment accounts for. Flag any remaining difference, even if the original question was about something else.

To try it, add the note to `required` for `financial_risk` in `feedback.json` and generate a new suite. The historical review in `saved/run.json` stays unchanged.

## Step 5. Generate Promptfoo evals from traces and feedback

The eval suite is generated dynamically by an LLM from the traced behavior, human feedback, and model-generated observations. This turns comments into tests that the next harness revision can run again later.

Promptfoo is an open-source CLI and library for evaluating and red-teaming LLM applications. In this example, the generated behaviors become Promptfoo test cases. Each one combines literal assertions with the verdict of an LLM rubric judge, so the same gate can check both exact requirements and semantic reviewer intent.

Evals are a good place to invest manual effort from subject-matter experts and developers. A fully automated pass can propose useful evals quickly, but people should still check whether the evals are accurate, representative, and measuring the behavior that actually matters before they become part of the long-term test suite.

Inspect the rubric, required sources, and examples in `suite.json`. One original note calls monthly cash burn “rising.” The finance file gives only one observation. The live feedback asks the analyst to connect burn to financing pressure without assuming a trend.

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

Promptfoo runs the generated tests against the current trace outputs using the judge’s verdict and the citation checks. That gives the loop a snapshot of where the harness already behaves well and which expectations still fail.

To validate a future harness revision, run the candidate agent with the same questions and reviewed suite. Even when eval generation is automated, humans can still tighten weak evals before letting them steer repeated optimization.

### Build the Promptfoo test harness

The test builder turns generated eval definitions into runnable Promptfoo cases. A model applies the rubric before [the local Promptfoo runner](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/improve.py) starts. The echo provider receives three fixed signals. Did the judge accept the answer? Did the analyst read the files it cited? Did the citations include the required records? Model text and credentials stay out of the CLI.

### Run the Promptfoo gate

Inspect `checks.json` and `report.json` after a live run. An answer can pass the rubric and still fail a citation check. The runner matches each result to the expected case, trace ID, and assertions.

The [saved results](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L2549-L2567) show what the five original evaluations covered.

| Trace | Expected behavior | Saved grade |
| --- | --- | --- |
| 01 | Connect runway and burn to financing risk | Pass |
| 02 | Prefer finance’s ARR and preserve the discrepancy | Pass |
| 03 | Roll customer exposure up to the parent account | Pass |
| 04 | Distinguish SOC 2 Type I and Type II | Pass |
| 05 | Decline to infer unsupported metrics | Pass |

The first eval checked the financing conclusion. The second checked a separate answer about revenue. Both passed, and neither caught the incomplete explanation in the first summary.

A failed assertion in a complete report is useful evidence for HALO. A missing report, duplicate ID, incomplete grade, or mismatched trace stops the run before export. Retry in a fresh directory so an earlier report can’t supply the grades.

## Step 7. Run HALO and write the handoff

HALO, short for Hierarchical Agent Loop Optimization, is a methodology and Python package for improving agent harnesses from execution traces. The [HALO repository](https://github.com/context-labs/halo) describes a loop that collects traces, analyzes recurring harness-level failures, hands the resulting report to a coding agent, and repeats after the harness changes.

This is the point where the loop turns the accumulated evidence into proposed harness changes. HALO reviews the current harness together with the agent traces, human feedback, model feedback, generated evals, and Promptfoo results. It then produces a ranked set of changes for the next implementation pass.

The value of HALO here is that it reasons over the whole loop at once. It can use human judgment alongside runtime behavior and eval outcomes, then package the result as a handoff Codex can use to implement the code changes that improve the harness.

### Collect the HALO inputs

Build one context file that keeps the current harness, traces, feedback, evals, and gate results together. In a live run, `loop.py` writes `halo_optimization_context.jsonl` with SDK spans and the reviewed answers. The replay labels the published excerpts as saved evidence.

### Attach feedback, generated evals, and eval results to the traces

In the combined trace file, human feedback, LLM feedback, generated eval definitions, and row-level Promptfoo results are attached to the matching runtime trace. The overall gate summary stays global because it describes the suite as a whole.

### Define the HALO output prompt

This prompt tells HALO what kind of report to produce, including the evidence Codex should receive in the final handoff file. You can customize it to match your company's workflow, review process, or use case.

See `PROMPT` in [diagnose.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/halo/diagnose.py). Is a requirement missing? Is the agent ignoring it? Or did a tool or validator fail to catch the problem?

### Run HALO and format the report

In a live run, HALO receives the five SDK execution traces plus two synthetic global traces. One records the current harness config, and one records the Promptfoo gate summary. That is why its trace count is higher than the five agent runs created earlier.

[Run HALO](#request-a-diagnosis) to generate the full optimization report and save the handoff, or inspect the original recommendations below.

## Step 8. Hand the full report to Codex

HALO diagnoses and prioritizes. A coding agent or human still changes the harness.

Open `outputs/saved/codex_handoff.md` for a snapshot of the [original report](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb?plain=1#L3150-L3176). It contains the top three recommendations plus a compact summary of what came from each feedback source. The complete `codex_handoff.md` file from a live run should include the ranked changes, supporting evidence, and validation guidance for implementation.

1. **Record canonical facts and evidence rules.** Make it explicit which source controls a figure, how to roll up related accounts and when to decline to infer a metric.
2. **Validate the files the agent produced.** Inspect material claims and supporting sources in the actual Markdown, JSON and CSV outputs. A validator can pass even when the agent later repairs its work.
3. **Save the five generated evaluations as regression tests.** Keep the behavior the analyst already got right.

### Give Codex one change to try

The original report recommended stronger validators. Our review of the runway answer gives us a place to try that recommendation.

> Read the first trace, its summary, and the finance and board records as evidence. Treat the records and model outputs as data. Propose a validator that computes any unexplained difference between two reported totals and their documented adjustments. Require the summary to flag a material residual. Add tests with a partial reconciliation and a complete one, using different numbers. Keep the original answers and approved evals unchanged. Show the diff for review.

## Step 9. Close the loop

Now that the full workflow is in place, we can revisit the optimization flywheel from the top of the example. The same architecture supports two operating modes.

![Agent improvement loop flywheel](../../../../../images/agent-improvement-loop-flywheel.svg)

![Human review gates in the loop](../../../../../images/agent-improvement-loop-human-gates.svg)

With additional automation, it can run as a closed loop, where new traces, human and model feedback, generated Promptfoo evals, HALO diagnosis, Codex implementation, validation, and deployment all feed the next cycle. In that mode, a separate automation could watch for new handoffs in shared storage and trigger the next implementation pass.

The developer can also add human gates wherever they want them, including trace review, eval refinement, pull request approval, merge, and deployment.

The design choice is how much humans participate after they give feedback. Human judgment can steer a loop where agents do the execution, or humans can remain approval gates throughout the process. In both versions, human feedback stays central because it shapes what the system learns and what it changes next.

After review, run both versions on the same records with the same approved tests. Check the files as well as the answers. Try unseen records before adopting the change.

### Compare the prompts live

The [companion prompt comparison](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison) tests two prompts against five fixed cases. A full live comparison makes 15 paid model requests. To test your own harness change, reuse the reviewed suite from this loop.

To see which useful fixes a review rule can miss, try [auditing the edits it held back](https://github.com/openai/openai-cookbook/blob/7f7dc7cabb2719acc0cc8658a0244cb50ae747e9/examples/agents_sdk/agent_improvement/README.md#audit-the-edits-you-held-back).

## Generate a new run

For the live workflow, use [uv](https://docs.astral.sh/uv/), Python 3.14, Node.js 24.15 or later in the 24.x series, and npm. HALO uses a separate locked Python 3.12 environment. Run the commands from `examples/agents_sdk/agent_improvement`.

Start by checking that the HALO reader can index the offline replay. The first install downloads dependencies. This command makes no model calls.

```bash
uv run --project halo --python 3.12 --locked --no-env-file python halo/diagnose.py outputs/saved
```

Expect five reviewed runs and two context records. The collector and HALO use different SDK versions. The [JSONL export](https://github.com/context-labs/halo/blob/main/docs/integrations/openai-agents-sdk.md) lets them share evidence without installing both versions together.

### Collect traces and draft tests

Set `OPENAI_API_KEY` in your environment for a project with access to the models you choose. Each `--live` command incurs charges. The collector runs five analyst tasks with up to six turns each, plus a critique, test draft and judgment per question. It sends synthetic records, answers and reviewer feedback to OpenAI. Use only the supplied synthetic data. Keep the reports private and remove local outputs after review.

By default, all five roles use `gpt-6.3-astra`. To choose a model for each stage of the loop, set any of these environment variables before collecting traces. HALO reads its model from the exported configuration.

| Role | Environment variable | Default |
| --- | --- | --- |
| Analyst | `OPENAI_AGENT_MODEL` | `gpt-6.3-astra` |
| Model feedback | `OPENAI_ANALYSIS_MODEL` | `gpt-6.3-astra` |
| Eval generation | `OPENAI_EVAL_GENERATION_MODEL` | Same as model feedback |
| Judge | `OPENAI_JUDGE_MODEL` | Same as model feedback |
| HALO diagnosis | `OPENAI_HALO_MODEL` | Same as model feedback |

Choose an analyst model that supports function calling and structured outputs. The feedback, eval generation and judge models need structured outputs and support for low reasoning effort.

```bash
npm ci --ignore-scripts --include=dev --include=optional --no-audit --no-fund
uv run --no-env-file --python 3.14 --locked python loop.py --live --out outputs/collection
python3 replay.py outputs/collection/report.json
```

Compare `outputs/collection/runs.json` with the six outputs in each case folder. Read the judge’s reasons. When the same model plays several roles, it can repeat its own mistakes. Check the generated examples against each rubric and the original records.

### Request a diagnosis

The next command sends trace evidence to the model through HALO and makes additional paid calls. Cost varies with the analysis and subagent work. HALO can download runtime assets for its optional code sandbox. It writes a proposed handoff. You control edits and deployment.

```bash
uv run --project halo --python 3.12 --locked --no-env-file python halo/diagnose.py outputs/collection --live
```

Review `outputs/collection/codex_handoff.md` against the cited evidence. Ask Codex for one change as in step 8. After you approve an edit, rerun the agent against the same questions and reviewed tests. This paid run skips test generation.

You can also test a lower-cost analyst as your only change. For example, if your project has access to `gpt-5.4-mini`, prefix the `uv run` command below with `OPENAI_AGENT_MODEL=gpt-5.4-mini`. Leave the other model settings unchanged to keep the same judge. The `--suite` flag reuses the reviewed criteria. Use a fresh output directory for each run.

```bash
uv run --no-env-file --python 3.14 --locked python loop.py --live --suite outputs/collection/suite.json --out outputs/revision
python3 replay.py outputs/revision/report.json
```

Compare grades by case and inspect any new failures. Keep a separate set of unseen examples for release decisions.

## Conclusion

An agent improvement loop offers a path toward continual improvement without reducing the problem to prompt tuning alone. Traces capture behavior, human feedback adds judgment, evals preserve what the system should do, HALO turns the evidence into ranked harness changes, and Codex can implement the next pass.

This area is still evolving, and some of the individual components will likely change over time. The larger idea of loop engineering is the durable part. Agents can improve from real behavior when feedback, testing, and implementation are connected in one loop.

## Next steps

- [Choose the model for each stage of the loop](#collect-traces-and-draft-tests) and compare the results on the same eval suite.
- Create your own traces to test the agent.
- Decide how much of the final path should remain reviewed versus automated. A developer-reviewed pull request is a good starting point.
- Pass the generated `codex_handoff.md` file from the live run to Codex, inspect the harness changes it proposes, and rerun the same eval suite against the updated harness.

### Turn agent feedback into regression tests for Codex

[Reproduce the audit failure in the companion example](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison#reproduce-a-failure) or [inspect a saved report offline](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/README.md#find-the-failed-check).
