# Replay an agent evaluation

Inspect a saved Promptfoo report to see why an agent failed a check. You need Python 3.11 or later. The replay uses the standard library and needs no API key.

## Find the failed check

From an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), run the [replay script](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/replay.py).

```bash
cd examples/agents_sdk/agent_improvement
python3 replay.py
```

The [saved example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/demo.json) has two checks. One passed. In the other, the agent claimed an audit had finished. Look for `audit-status`, trace `demo-2`, and the grader's explanation. Ask the agent to cite the audit stage before claiming completion, then compare the same checks after the change.

## Inspect a new run

Use the same directory for the rest of this guide. Open `../agent_improvement_loop.md` in your checkout for the [full walkthrough](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement_loop.md). Use Python 3.14, [uv](https://docs.astral.sh/uv/), and Node.js 24.x starting at 24.15 with npm. The demo grades fixed answers locally with the locked Promptfoo CLI. Use a new output directory each time.

```bash
npm ci --ignore-scripts --include=dev --include=optional --no-audit --no-fund
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python improve.py --out outputs/demo
python3 replay.py outputs/demo/report.json
```

Expect `security-baseline` to fail and `security-candidate` to pass. Check the two answers against the same security overview in `documents.json` and find **Improved for security** in `outputs/demo/codex_handoff.md`.

The script reads single-provider Promptfoo reports with flat assertions and a trace ID for each evaluation. It exits successfully when a recorded answer fails an assertion. It rejects execution errors, duplicate evaluation IDs, and incomplete rubric grades. A report alone cannot tell you which tests are missing. The walkthrough uses the original test list to verify the report before writing a Codex handoff.

Keep reports private. If a grader failed, repeat the run in a fresh output directory before changing the agent. See [Run and compare Promptfoo evals](https://developers.openai.com/api/docs/guides/promptfoo-evals) for more on choosing tests.

## Compare two prompts with the Agents SDK

Set `OPENAI_API_KEY` for a project with access to `gpt-6.3-astra`. With `--live`, a full run makes 15 paid requests. It sends five fictional questions, their records, answers and feedback to OpenAI. Keep the local traces, judgments and reports private, then remove the output directory after inspection. Rerunning in a new directory repeats the paid requests.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python improve.py --live --out outputs/live
python3 replay.py outputs/live/report.json
```

Look for ten results. Match each trace ID with the answer and grader explanation in `outputs/live/traces.json`. Review the proposed priorities in `outputs/live/codex_handoff.md` before asking Codex to change a prompt. A missing handoff means the comparison didn't finish. Check the fixtures and CLI installation before retrying.

## Run the local tests

The first command tests replay without dependencies. The second uses uv and Python 3.14 for the comparison tests. Neither command calls the API.

```bash
python3 ../test_agent_improvement_workspace.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_loop.py -v
```

## Maintenance

The live comparison is a candidate pending a maintainer and review date. CI runs both test suites, Ruff, and the local Promptfoo demo. Repeat the live comparison when changing dependencies, models, prompts, or test cases. If maintenance stops, identify a replacement and update links to both the replay and the comparison.
