# Replay an agent evaluation

Inspect the evidence behind an agent change before running the full
[agent improvement loop](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement_loop.ipynb).
From the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook),
run the [replay script](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/replay.py)
with Python 3.11 or later. This replay needs no credentials or packages.

```bash
python examples/agents_sdk/agent_improvement/replay.py
```

The synthetic [saved run](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/agent_improvement/demo.json)
has two checks. One passed. In the other,
the agent claimed an audit had finished. Look at `audit-status` in the output
to find the trace and the grader's explanation. A useful next change would be
to ask the agent to cite the audit stage before it claims completion. Run the
same checks again after a change to see whether that helped.

## Inspect your own run

Use a single-provider report with the same flat assertions as the notebook.
Replace the path below with your local report. Keep reports private if they
include customer data.

```bash
python examples/agents_sdk/agent_improvement/replay.py path/to/promptfoo_results.json
```

The script reads recorded grades and exits successfully even when an agent
fails a check. It stops with an error if it cannot confirm that every declared
rubric received a grade. Use the complete export from the notebook's pinned
Promptfoo version. If a grader was unavailable, fix that before using the
results to change your agent.

Only the notebook has the full suite to check for missing results.
The live steps run agents and graders and can incur costs.

See [Agent evals](https://developers.openai.com/api/docs/guides/agent-evals)
for more on choosing tests. To run the local checks, use
`uv run --with openai python examples/agents_sdk/test_agent_improvement_workspace.py`.
