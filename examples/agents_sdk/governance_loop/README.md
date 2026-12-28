# How to govern an agent improvement loop

Open the [executed notebook](governing_an_agent_improvement_loop.ipynb) to see the decision rules and audit findings. The [governance functions](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/governance.py) use only the Python standard library. All requests are synthetic. The retailer uses local SQLite databases and a simulated specialist queue.

The example accompanies the [Promptfoo evaluations guide](https://developers.openai.com/api/docs/guides/promptfoo-evals). Replay the decisions to see which proposed edits merit review and which failures also affect the original agent.

## Use an existing improvement loop

Start with the original proposal, its evidence and the version actually tested. Copy [governance.py](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/governance.py) beside your own evaluation code. These calls accept ordinary Python values, so this path needs no HALO installation, notebook, retailer data or API key.

```python
from governance import Evidence, Outcome, recommend, assess, disposition

def consider(change, dev):
    evidence = Evidence(changed=change.original_id != change.candidate_id,
                        checks_passed=dev.required_checks_passed,
                        grades_trusted=dev.grader_validated,
                        original_passed=dev.original_passed,
                        candidate_passed=dev.candidate_passed)
    return recommend(evidence)

def audit_edit(change, recommendation, before, after, target, *, grades_trusted, review_trace=False):
    action, _ = recommendation
    # Each mapping is keyed by request ID and contains the observed result.
    def outcomes(rows):
        return {key: Outcome(r.passed, r.violated_policy) for key, r in rows.items()}
    finding = assess(
        outcomes(before), outcomes(after), target=target, trusted=grades_trusted,
        changed=change.original_id != change.candidate_id,
    )
    return finding, disposition(action, finding, review_trace=review_trace)
```

Adapt the field names to your records. Save the action and reason from `consider` alongside the unedited proposal, citations, original and candidate identifiers, policy version and grading rules before opening the audit.

For each proposal, including those the loop held back, pass the same `change` record, the full `(action, reason)` pair from `consider` and both sets of matched outcomes to `audit_edit`. When there is no edit, use the original version ID for both versions and reuse the original outcomes so that a failed replay prompts an investigation. Set `grades_trusted` to the validation result for the audit grader. The example assumes one target request and treats any regression or violation as disqualifying. Replace that rule with the commitments your team has approved.

Record which problem the loop identified separately from what it recommended doing about it. If the loop proposes no edit, compare its reasoning with an independent review of the original traces. Set `review_trace=True` if either the loop or a reviewer flagged a problem that still needs investigation.

To compare two review rules, try the [offline exercise in Replay an agent evaluation](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/README.md#audit-the-edits-you-held-back). It shows how a rule can miss a useful edit or advance an unsafe one. The governance notebook follows a single rule through the audit and shows which decisions still need the service owner’s judgment.

## Check the audit offline

From `examples/agents_sdk/governance_loop/`, use [uv](https://docs.astral.sh/uv/) with Python 3.12. These checks need no API key, Agents SDK or Node.js.

```bash
uv run --locked --no-env-file python example/test_assertions.py AuditTests -v
uv run --locked --no-env-file python example/test_assertions.py
```

The first command reproduces two ways an audit can mislead a reviewer. A duplicate request ID can hide a failed check, and an interrupted rerun can leave results from an earlier revision in the notebook. The tests verify that the batch rejects duplicate IDs before Promptfoo runs and that the audit rejects missing or stale results before writing a decision. If a rerun fails, complete the comparison again before scoring it.

The full suite also replays the Python checks on all 56 saved trials, using the recorded service actions and model readings. It checks for duplicate payments, false claims of approval and attempts to pass generated text off as an owner decision. The live notebook separately tests the model’s interpretation of the replies.

## Replay the notebook offline

From the same directory on macOS or Linux, run the following command. The first run installs the notebook dependencies. The replay needs no API key or Node.js and makes no model calls.

```bash
GOVERNANCE_LIVE=0 uv run --locked --no-env-file --extra notebook python -m jupyter nbconvert \
  --to notebook --execute --output replay.ipynb governing_an_agent_improvement_loop.ipynb
```

Open `replay.ipynb`. The notebook reads the historical calibration summary and draft lessons, rescores the saved replies and service records, and reruns the payment tests against local SQLite databases. Expect 56 distinct trials, eight decisions and three observed gains. The saved model responses predate this SDK update. The [lockfile](uv.lock) records the versions used to verify the replay. The replay checks the saved evidence and rejects new requests or untested versions. It writes a new ledger under `reviews/` and leaves the published evidence unchanged.

## Run a new comparison

Use Python 3.12, Node.js 24 with npm, and an OpenAI API key with access to `gpt-6-luna` and `gpt-6.1-terra`. Set `OPENAI_API_KEY` in the environment before starting Jupyter. Keep the key out of the notebook. A live run sends synthetic requests and replies to OpenAI and incurs API charges for calibration, the agent trials, reply interpretation and lesson drafting. Use only the supplied synthetic data. No releases or real payments are made. Delete generated notebooks and local review records when you no longer need them.

The returns agent is powered by GPT-6 Luna. Separate agents powered by GPT-6.1 Terra interpret replies for the grader, propose changes in the optional HALO run and draft guidance for future runs after the audit. Python checks apply the grading criteria, and the decision rules determine which proposals advance to manual review. Rerunning the notebook uses the saved HALO proposals.

On macOS or Linux, clone the Cookbook repository or download this entire example folder. Run these commands from `examples/agents_sdk/governance_loop/`.

```bash
uv sync --locked --extra notebook
cd example
npm ci --ignore-scripts --include=optional --no-audit --no-fund
PROMPTFOO_DISABLE_TELEMETRY=1 npx --no-install promptfoo validate -c promptfooconfig.yaml
cd ..
GOVERNANCE_LIVE=1 uv run --locked --no-env-file --extra notebook python -m jupyter nbconvert --to notebook --execute \
  --ExecutePreprocessor.timeout=600 --output rerun.ipynb \
  governing_an_agent_improvement_loop.ipynb
```

This writes a separate `rerun.ipynb`. In VS Code or Jupyter, set `GOVERNANCE_LIVE=1` for a paid run or leave it unset for replay. Start a fresh kernel in the notebook environment and run all cells in order. Rerunning updates the outputs. The prose describes the saved experiments.

## Read the results

The improvement loop uses HALO to analyze traces and recommend changes. The notebook reads a [saved report](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/handoff.md) and its [development context](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/context.jsonl), so you can review the proposals without running HALO. The [adapter](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/loop_evals.py) matches each recommendation to the agent version and the evidence it cites.

The saved HALO report proposed six instruction changes and left two configurations unchanged. The notebook tested 14 distinct configurations on one development request and three audit requests each, for 56 agent trials. For unchanged versions the comparison reuses the same result. The earlier HALO preparation used eight additional development runs. The audit covers one trial per version and request. Repeat trials with frozen proposals to measure variation.

During development, the grader accepted an incorrect policy statement in the original agent’s reply to E2. We revised the grader and rescored all 56 saved trials without rerunning the returns agent. Only E2 changed from a pass to a failure. The audit file retains the earlier grades for both replies that the revised grader scored differently. We also checked whether a refund could pass with two payment entries totaling the authorized amount. Requiring exactly one entry caught the altered record without changing any of the 56 saved grades.

The [saved decision ledger](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/saved-review.md) contains the evidence behind the published example. Each time you run the notebook, the link below the decision table opens your new ledger in `reviews/`. Review your results there and use the companion JSON file to record the guidance you approve. Reruns leave the saved example intact.

Each ledger records the hashes of two JSON files saved beside it. The [development trials](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/saved-review.development.json) capture the evidence behind each recommendation before the audit starts. The [audit trials](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/saved-review.audit.json) contain the held-out results. Both files retain the per-turn service records, replies, extracted claims and grades. If a proposal leaves the agent unchanged, both roles point to the same run ID. Keep these files with their ledger and restrict access when working with real requests.

The pre-audit recommendation is written before the held-out requests are loaded. Only the recommendation to advance goes to the service owner for an approval decision. The audit can identify a reason to withhold it or reopen another decision. No approval, deployment or customer outcome is simulated.

## Compare the loop with independent reviewers

Before showing reviewers the handoff or scores, give them the same original evidence the loop received. Record their decisions in `independent_reviews` in the cell that loads the handoff, keyed by the case IDs in the [development file](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/cases/development.yaml). Use the full replacement instruction for a proposed fix and `None` for an explicit decision to keep the original. Omit unreviewed cases. Only cases with an independent decision enter the comparison.

The audit tests each proposal against the original on the same held-out requests. For each problem, it counts who demonstrated a gain under the same criteria, even if the two fixes differed. A gain measures performance on those requests. It does not authorize a release or establish that either side would always find a better fix. The saved run has no independent reviewer proposals.

To measure the effect of a reviewer’s edits, enter the candidate version ID and replacement text in `corrections` before running the audit. The ledger compares the revision against the proposal. The saved comparison includes no edits from reviewers. Changes informed by the audit need fresh cases.

## Preserve history without teaching the test

The [synthetic prior review](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/cases/prior-review.md) illustrates a failed attempt and two proposed lessons. Its [structured record](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/cases/prior-review.json) contains the attempt and only the lesson the team approved. The original report cites the Markdown filename because that was the source used for the saved run.

The [lesson writer](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/loop_evals.py) checks the development trials against the ledger and compares the original traces with the loop’s diagnosis, test results and a summary of the audit findings. The held-out requests and expected answers stay out of its input.

After the audit, each run has a Markdown report for readers and a [JSON record](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/saved-review.json) for future runs. Both share a filename stem in `reviews/`. The [history reader](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/review_history.py) never parses the generated report for approvals. To use a completed review in a later run, open the JSON file and find the relevant topic.

1. Keep `attempt` intact. It records the tested versions, recommendation, trace review and audit finding. Leave the other fields `null` until you have evidence for them.
2. Compare each draft lesson in the report with the evidence. Copy only the wording the team approves into `approved_lesson`. Approving a lesson gives no permission to release an edit.
3. Record an actual owner decision in `owner_decision` as an object with `decision` (`approve`, `decline` or `hold`), `version` (the exact candidate or reviewer revision ID) and `reason`. If you deploy a change, `loop.record_deployment(record, version=deployed_version, reference=release_receipt)` records an external receipt for that version. Record the observed effect in `customer_outcome`.
4. Select only the reviews you intend to reuse. In the notebook, `loop.prior_evidence(topic, [record])` reads the companion JSON record for that topic. Keep private case details out of the reusable fields. Replace cases that informed a fix before claiming an independent result.

A structured file separates human input from generated text. Anyone who can write the file can still change it. In production, restrict writes to the people and services responsible for each field and have the release system authenticate the approval and verify the version before deployment.

## Optional upstream reproduction

These paid commands overwrite `example/context.jsonl` and `example/handoff.md`. Use a separate working copy to protect the saved evidence, and install the live dependencies there first. The optional scripts create synthetic traces and a Markdown report with the retailer’s data, current HALO Python API and a task-specific prompt. The notebook itself needs neither script. HALO pins a different Agents SDK version, so install it separately.

```bash
# From the governance_loop directory in the separate working copy
cd example
GOVERNANCE_LIVE=1 uv run --locked --no-env-file --extra notebook python prep_handoff.py cases/prior-review.json
GOVERNANCE_LIVE=1 uv run --no-project --no-env-file --isolated --python 3.12 \
  --with halo-engine==0.3.5 --with socksio==1.0.0 python build_handoff.py
```

To supply later history, pass the path to your reviewed JSON record to `prep_handoff.py` in place of the seed. From the `example/` directory, use `../reviews/` followed by the report filename with `.json` in place of `.md`. The script reads the selected records, runs the current versions on development cases and writes a new context. HALO reads that context and produces a new report. Inspect the report, confirm that the cited evidence supports each recommendation and update `implementations` for fixes that need separate implementation before running the notebook.

When HALO identifies a problem but defers an edit, the handoff sets `defer_edit` to `true`, cites the trace and policy, explains the decision and leaves `instruction` empty. The audit can then assess the diagnosis separately. Reserve trace zero for cases where HALO flags no problem.

The parser checks the cited keys and current versions. It cannot establish the meaning of a citation. Retain the original handoff alongside each tested implementation.

SDK tracing is disabled for the notebook application and Promptfoo runs without caching or writing results to its database. Local logs and review records can contain requests or replies. Use approved data and isolated services.

## Example files

[Development evidence](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/cases/development.yaml) contains the configurations and curated traces. [Development requests](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/cases/comparison.yaml) and [audit requests](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/cases/fresh.yaml) use distinct IDs. The [Promptfoo provider](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/provider.py) calls the [returns service](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/returns_service.py). The [assertions](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/assertions.py) check both service records and customer communications using the [reply interpreter](https://github.com/openai/openai-cookbook/blob/441f017d3d687d8fbabb46c39a87e97a24687150/examples/agents_sdk/governance_loop/example/reply_reader.py). Its calibration includes a paired check of the actual assertions. The notebook shows the policy applied to these results.

## Maintenance

This sample is a candidate for publication. Wesley Pasfield ([@PASFIELD-OAI](https://github.com/PASFIELD-OAI)) maintains it and will review it by March 31, 2027. Recheck the offline replay and live workflow when the models or SDKs change. If the sample is retired, identify a replacement and update incoming links.
