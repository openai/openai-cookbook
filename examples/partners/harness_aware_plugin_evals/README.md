# Evaluate a local employment data plugin

[Follow the walkthrough](harness_aware_plugin_evals.md) to compare five fictional employment and price questions across a resolver, a Responses API loop and a Codex plugin. The two tools run locally. They never query the Bureau of Labor Statistics.

## Start with the recordings

From the Cookbook root, use [uv](https://docs.astral.sh/uv/) and Python 3.14. The first run installs the three direct [dependencies](requirements.txt) and their dependencies. No account, API key, Node.js or notebook server is needed for replay.

```bash
cd examples/partners/harness_aware_plugin_evals
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evaluate.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s tests -t . -v
```

The resolver should pass 5/5. The [recordings](data/) should score 5/5 for the standalone loop, 3/5 for Codex and 5/5 for Codex with server guidance. The two failed checks are the lesson. A score measures tool behavior. Check the answer separately before trusting the prose or values.

## Run all five questions live

This sends the [five fixed questions](cases.json) and fictional tool results to OpenAI and **incurs API charges**. Use a project key with access to `gpt-6-luna`. Set `OPENAI_API_KEY` through your normal secret manager. The script ignores local `.env` files. Use a clean shell with the standard OpenAI API endpoint.

Install a trusted [Codex CLI](https://learn.chatgpt.com/docs/codex/cli) on your `PATH` with local plugin support. Check that `codex plugin add --help` and `codex exec --help` work. The runner needs `--no-subagents`, `--ephemeral`, `--web-search disabled` and JSON events with structured MCP results. Review [the plugin](marketplace/plugins/bls/.codex-plugin/plugin.json) and [server](server.py) before running. MCP tools execute local code outside the model's read-only workspace.

From the same example directory, run the following command once. It makes up to 25 standalone Responses requests and starts **10 separate Codex turns**. Each turn can make several billable requests. Each uses a temporary home and a new instance of the bundled plugin. Cleanup happens on normal exit and handled errors. The runner prints scores and tool counts and keeps no new trace files.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python evaluate.py --live
```

A completed evaluation exits successfully even when some cases fail. Live scores can vary. A failed connection, incompatible CLI, incomplete turn, missing suite-wide tool traffic or step limit stops the run. If it stops, check key access, the CLI flags and the local tests before retrying. Retrying starts the entire paid comparison again. The runner never substitutes a recording for a live result.

## Change the experiment

- Edit [the cases](cases.json) to set the expected top series for each indicator. One winner permits one fetch. A tie or empty list forbids any fetch.
- Update [the fixture](server.py) and [the grader](grading.py) together when adapting to a different domain. The gap check recognizes CPI terms in this dataset. [The entry point](evaluate.py) and [Codex adapter](codex_plugin.py) share one model setting.
- Keep the original Promptfoo recordings with their original case names and queries. Replay rejects missing, duplicate or mismatched cases. The [original study](https://github.com/openai/openai-cookbook/blob/b5521a531be298393de15fc74f814ae0330b5c1d/examples/partners/harness_aware_plugin_evals/harness_aware_plugin_evals.ipynb) has the historical configuration and larger benchmark.

CI runs the offline tests above, including two real stdio sessions, and checks the Python files with Ruff.

```bash
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

## Maintenance

Use this example with the [plugin guide](https://developers.openai.com/plugins/build/plugins) to diagnose why a working resolver can still produce an incorrect tool call. This candidate awaits an agreed maintainer and review date. Rerun the offline suite and paid comparison after a model, SDK, CLI or tool change. Compare failures by case before updating the example.
