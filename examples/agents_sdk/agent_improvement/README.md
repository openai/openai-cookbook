# Replay an agent evaluation

Inspect the evidence behind an agent change before running the full
[agent improvement loop](../agent_improvement_loop.ipynb). From the repository
root, use Python 3.11 or later. This replay needs no credentials or packages.

```bash
python examples/agents_sdk/agent_improvement/replay.py
```

The synthetic [saved run](demo.json) has two checks. One passed. In the other,
the agent claimed an audit had finished. Look at `audit-status` in the output
to find the trace and the grader's explanation. A useful next change would be
to ask the agent to cite the audit stage before it claims completion. Run the
same checks again after a change to see whether that helped.

Pass a path to the notebook's `promptfoo_results.json` to summarize your own
single-provider run. Keep reports private if they include customer data.
The command reads the recorded grades and exits successfully for a graded
report, even if an eval failed. A failed rubric check needs the grading
metadata from the notebook's pinned Promptfoo version. If an export omits
that evidence, verify the grader before using the result. Only the notebook has the full suite to check
for missing results. The live steps run agents and graders and can incur costs.

See [Agent evals](https://developers.openai.com/api/docs/guides/agent-evals)
for more on choosing tests. To run the local checks, use
`uv run --with openai python examples/agents_sdk/test_agent_improvement_workspace.py`.
