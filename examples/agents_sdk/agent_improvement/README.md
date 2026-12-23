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

Follow the [agent improvement walkthrough](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement_loop.md) to generate a new report. It includes a local demo and a separate paid comparison with the Agents SDK. From the same directory, replay the demo report with this command.

```bash
python3 replay.py outputs/demo/report.json
```

The script reads single-provider Promptfoo reports with flat assertions and a trace ID for each evaluation. It exits successfully when a recorded answer fails an assertion. It rejects execution errors, duplicate evaluation IDs, and incomplete rubric grades. A report alone cannot tell you which tests are missing. The walkthrough uses the original test list to verify the report before writing a Codex handoff.

Keep reports private. If a grader failed, repeat the run in a fresh output directory before changing the agent. See [Run and compare Promptfoo evals](https://developers.openai.com/api/docs/guides/promptfoo-evals) for more on choosing tests.

## Run the local tests

The first command tests replay without dependencies. The second uses [uv](https://docs.astral.sh/uv/) and Python 3.14 for the comparison tests. Neither command calls the API.

```bash
python3 ../test_agent_improvement_workspace.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_loop.py -v
```
