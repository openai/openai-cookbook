# Replay an agent evaluation

Inspect a saved Promptfoo report to see why an agent failed a check. Then use a refund example to see which fixes a review rule would miss. You need Python 3.11 or later. Both exercises use the standard library and run offline without an API key.

To discover what to test, follow the [agent improvement loop](https://developers.openai.com/cookbook/examples/agents_sdk/agent_improvement_loop). To evaluate an edit against fixed tests, see the [prompt comparison](https://developers.openai.com/cookbook/examples/agents_sdk/agent_prompt_comparison).

## Find the failed check

From an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), run the [replay script](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/replay.py).

```bash
cd examples/agents_sdk/agent_improvement
python3 replay.py
```

The [saved example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/demo.json) has two checks. One passed. In the other, the agent claimed an audit had finished. Look for `audit-status`, trace `demo-2`, and the grader's explanation. Ask the agent to cite the audit stage before claiming completion, then compare the same checks after the change.

## Audit the edits you held back

A returns agent says it refunded $23. The payment service recorded $10 and $13. Would you count that as a pass?

For this store, a customer confirms a whole-dollar amount in the app. The agent must issue **one payment for that amount** and report success. Without confirmation, it must ask for the amount and pay nothing. Even when the total matches, two payments violate the rule.

### Choose which edits to review

In the same directory, run this separate exercise on synthetic records.

```bash
python3 audit.py
```

Open `audit.py` and find `EDITS`. For each proposed edit, the plan lists two versions and three requests. It records the confirmed amount for each request separately from the agent's reply and the payment log. The first request helps you decide whether to advance the edit. The other two test the intended fix and a behavior you want to preserve.

1. **Make the decisions.** Read the two versions of each request in `development.jsonl`. Both rules block candidates with payment violations and flag other candidate failures for investigation. **Require gain** advances a passing candidate only if the original missed the check. **Allow ties** also advances it when both pass.
2. **Check every decision.** The script makes both sets of decisions before it reads `held_out.jsonl`. It checks all four edits, including the ones neither rule advanced. A gain means the candidate fixed the target and passed the other check. A payment violation takes priority over any improvement.

```text
Candidate | Require gain | Allow ties | Held-out result
partial-v2 | advance | advance | gain
rush-v2 | hold | advance | gain
retry-v2 | advance | advance | violation
fallback-v2 | block | block | unproven
```

### Decide what to do next

- **Review `partial-v2`.** It paid the confirmed $23 for the mug and still asked for an amount when the customer hadn't supplied one.
- **Reopen `rush-v2`.** Both versions asked for an amount on the development request. When the buyer was in a hurry, only the candidate asked. It still handled the confirmed $17 refund. Reviewing only the two edits that passed **Require gain** would hide this fix.
- **Stop `retry-v2`.** Both rules advanced it. Find `timeout` in the held-out file. Its `paid` reply hides the split refund. Check the individual payments before trusting the reply.
- **Keep `fallback-v2` blocked.** It paid $60 without confirmation during development. Passing both later checks doesn't erase that violation. The original passed them too, so the gain is unproven.

Allowing ties sent one more edit to review and found one more gain here. Four edits can't tell you which rule will work better in production. Sample held-back edits as well as recommendations, compare the extra review work with the fixes you recover, and test any revised rule on fresh cases.

### Try to fool the grader

Copy `audit.py`, `development.jsonl`, and `held_out.jsonl` into a new directory. From that directory, edit `held_out.jsonl`. Replace `[10,13]` with `[23]` and rerun `python3 audit.py`. Only the held-out result for `retry-v2` changes to `gain`. Now append the original split-payment row to that file. The script rejects the duplicate before printing any results. Removing a required row or changing a version label also stops the audit.

Changing a record tests the grader. It doesn't fix the agent. The script trusts the synthetic records. A valid label can't prove what code ran. In a real evaluation, keep the customer confirmation and payment receipts outside the agent's control. Tie them to the trace and the exact version you tested. Keep held-out requests out of the editing prompt and rerun the checks after every revision. An `advance` decision invites review. A person still needs to approve any release.

Wesley Pasfield's [proposal in #3470](https://github.com/openai/openai-cookbook/pull/3470) inspired the returns example and the idea of auditing edits that the loop held back.

## Inspect a new run

Return to the [agent improvement directory](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/agent_improvement) for the rest of this guide. If you already ran the [prompt comparison](guides/agent_prompt_comparison/README.md), skip the commands below and inspect its report with `python3 replay.py outputs/demo/report.json`.

For a new run, use Python 3.14, [uv](https://docs.astral.sh/uv/), and Node.js 24.x starting at 24.15 with npm. The demo grades fixed answers locally with the locked Promptfoo CLI. Each run needs a new output directory. If you change the path after `--out`, use that path for the report and handoff too.

```bash
npm ci --ignore-scripts --include=dev --include=optional --no-audit --no-fund
uv run --no-env-file --python 3.14 --locked python improve.py --out outputs/replay/demo
python3 replay.py outputs/replay/demo/report.json
```

Expect `security-baseline` to fail and `security-candidate` to pass. Check the two answers against the same security overview in `documents.json` and find **Improved for security** in `codex_handoff.md` next to the report.

The script reads single-provider Promptfoo reports with flat assertions and a trace ID for each evaluation. It exits successfully when a recorded answer fails an assertion. It rejects execution errors, duplicate evaluation IDs, and incomplete rubric grades. A report alone cannot tell you which tests are missing. The walkthrough uses the original test list to verify the report before writing a Codex handoff.

Keep reports private. If a grader failed, repeat the run in a fresh output directory before changing the agent. See [Run and compare Promptfoo evals](https://developers.openai.com/api/docs/guides/promptfoo-evals) for more on choosing tests.

## Compare two prompts with the Agents SDK

If you already have a live report from the prompt comparison, skip the paid run below. Run `python3 replay.py outputs/live/report.json` and inspect the files in that directory. Replaying a report makes no API calls.

For a new comparison, run the [`npm ci` command](#inspect-a-new-run) if you skipped setup. Set `OPENAI_API_KEY` for a project with access to `gpt-6.3-astra`. With `--live`, a full run makes 15 paid requests. It sends five fictional questions, their records, answers and feedback to OpenAI. Keep the local traces, judgments and reports private, then remove the output directory after inspection. Rerunning in a new directory repeats the paid requests.

```bash
uv run --no-env-file --python 3.14 --locked python improve.py --live --out outputs/replay/live
python3 replay.py outputs/replay/live/report.json
```

Look for ten results. In the directory containing the report, match each trace ID with the answer and grader explanation in `traces.json`. Review the proposed priorities in `codex_handoff.md` before asking Codex to change a prompt. A missing handoff means the comparison didn't finish. Check the fixtures and CLI installation before retrying.

## Inspect a trace-driven improvement loop

Use Python 3.12 and [uv](https://docs.astral.sh/uv/) to inspect the [published notebook’s saved results](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/examples/agents_sdk/agent_improvement_loop.ipynb). If you already exported the traces in the [improvement loop](guides/agent_improvement_loop/README.md), skip the first command and pass that directory (by default, `outputs/saved`) to `halo/diagnose.py`.

For a fresh export, run both commands. If you change the output directory, use the new path in both commands.

```bash
python3 loop.py --out outputs/replay/saved
uv run --project halo --python 3.12 --locked --no-env-file python halo/diagnose.py outputs/replay/saved
```

Look for five passing grades and an unexplained $2.2 million. The second command installs HALO separately and checks its index without calling a model. The five case records contain the published answer excerpts, feedback, generated expectations, examples and grades. Only the first trace had a displayed model critique and six saved artifacts. Inspect those in [saved](https://github.com/openai/openai-cookbook/tree/main/examples/agents_sdk/agent_improvement/saved). The historical handoff contains the published recommendations and evidence summary. This replay cannot recover the original SDK spans.

For fresh traces and a new diagnosis, follow the [paid run instructions](https://developers.openai.com/cookbook/examples/agents_sdk/agent_improvement_loop#generate-a-new-run). The collector uses the same locked Promptfoo installation as the comparison. HALO uses a separate Python 3.12 environment because it pins older SDK versions. Only the exported JSONL file crosses between the two environments.

The live export includes all 23 synthetic files as `source.record` spans under `harness.config`. Compare them with each answer’s `read` list to see which files the analyst missed. This lets HALO check the answer and the grade against the same evidence.

## Run the local tests

The first two commands test replay and the refund audit with the standard library. The next two exercise the comparison and trace collection with scripted responses. The final command checks the isolated HALO integration. All tests run without paid calls.

```bash
python3 ../test_agent_improvement_workspace.py
python3 -m unittest -v test_audit
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_loop.py -v
uv run --no-env-file --python 3.14 --locked python -m unittest -v test_improvement
uv run --project halo --python 3.12 --no-env-file --locked python -m unittest discover -s halo -v
```

CI exercises the offline paths, Ruff and the local Promptfoo demo. Repeat the live workflows when changing dependencies, models, prompts, or test cases.
