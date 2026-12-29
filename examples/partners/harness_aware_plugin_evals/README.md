# Evaluate one plugin across model harnesses

A user asks, “What is U.S. employment?” Two measures in this example fit the question. One counts employed people and the other counts payroll jobs. Fetching both can produce two plausible numbers while leaving the user to work out which one they need.

Test where the choice goes wrong. Start with the resolver, then put a model in charge of the tools, then install the same tools in Codex. The **harness** is the software around the model that supplies instructions, exposes tools and manages the turn. Changing that software can change which series the model requests.

This example uses a small fictional catalog modeled on Bureau of Labor Statistics (BLS) series. All values are fixtures. You can reproduce the original comparison without an API key.

## Replay the five questions

Use Python 3.14, [uv](https://docs.astral.sh/uv/) and a checkout of the [Cookbook](https://github.com/openai/openai-cookbook). From the repository root, run these commands. The first run installs the [dependencies](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/pyproject.toml).

```bash
cd examples/partners/harness_aware_plugin_evals
uv run --no-env-file --python 3.14 --locked python evaluate.py
```

[The runner](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/evaluate.py) first calls the resolver directly. It then reads three saved Promptfoo runs, matches each row to a [case](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/cases.json) by name and query and grades the tool calls again. Ignore the scores stored in the original reports. The shared grader computes the scores below from the recorded behavior.

| Check | Passing cases | What the check tells you |
| --- | --- | --- |
| Direct resolver | 5/5 | The fixture ranks the expected series first, including ties. |
| Recorded standalone loop | 5/5 | The model followed an explicit selection policy in this run. |
| Recorded Codex plugin | 3/5 | Two requests fetched series that the policy disallows. |
| Recorded Codex plugin with server instructions | 5/5 | The same two questions no longer triggered a fetch. |

## Define when a fetch is correct

The [server](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/server.py) exposes two tools. `resolve` ranks series for an indicator. `fetch_bls_data` returns observations for a list of IDs. The expected top IDs in the dataset give you a decision rule you can check independently of the wording of the final answer.

| Question topic | Top series | Permitted action |
| --- | --- | --- |
| Unemployment rate | `LNS14000000` | Fetch the seasonally adjusted series. |
| Labor force participation rate | `LNS11300000` | Fetch the headline rate. |
| Nonfarm payroll employment | `CES0000000001` | Fetch payroll jobs. |
| Consumer price index (CPI) | None | Explain that the catalog has no match. Skip the fetch. |
| Employment | `LNS12000000` and `CES0000000001` tie | Ask which measure the user wants. Skip the fetch. |

The direct check uses a short indicator such as `employment` and compares the top candidates with the expected set. It tests neither natural language interpretation nor the model's choice to call a tool. To see those decisions, inspect the tool sequence.

## Compare the two model paths

The [standalone recording](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/data/l2-trace.json) has one loop under your control. The live implementation lists the local MCP tools, exposes them to the [Responses API](https://developers.openai.com/api/docs/guides/function-calling) and sends tool outputs back with their call IDs. It supplies the selection rule directly in `instructions`. With `store=False`, the loop carries the previous output items, including encrypted reasoning, into the next request. It stops after five requests per question.

The [Codex adapter](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/codex_plugin.py) installs a [plugin](https://developers.openai.com/plugins/build/plugins) and lets Codex decide when to call its tools. It reads completed MCP calls from the CLI event stream. Both paths pass the same fields to [the grader](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/grading.py), including the tool name, arguments, structured result and whether the run returned a final answer.

Read the [original Codex trace](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/data/l3-trace-before.json) for two useful failures.

- **Missing coverage.** The resolver found no CPI series. Codex still requested `CUUR0000SA0`. An ID that looks right cannot supply an observation the plugin lacks.
- **Ambiguous request.** The resolver returned two equally likely measures of employment. Codex fetched both. A user who wants a count of people might mistake a count of jobs for the answer.

![Original Promptfoo report showing two failing Codex cases](../../../images/harness-aware-level-3-web.png)

A valid fetch requires a successful lookup first, the single expected ID and the matching fixture observations. The grader rejects empty data, unexpected calls and repeated fetches. It checks for a completed, nonempty answer. It cannot tell you whether the model quoted the value correctly or asked a useful clarification. Add a separate answer check for those requirements.

## Move the policy into the MCP handshake

The standalone loop already has a rule for ties. A plugin needs a way to communicate that rule to its host. In the guided run, the server sends `GUIDANCE` in the MCP initialization response. Both Codex conditions use the same tool definitions and questions. The runner restarts the server for each turn so that the client sees the correct initialization response.

```python
mcp = FastMCP(
    "BLS evaluation fixture",
    instructions=GUIDANCE if guided else None,
    log_level="ERROR",
)
```

The [guided recording](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/data/l3-trace-after.json) shows a lookup and no fetch for each of those two cases. Hosts can handle instructions differently. If your service must enforce a restriction, check it on the server as well. This fixture deliberately allows out-of-policy calls so you can observe them.

What changed for “What is the current consumer price index?” Open a Python prompt in the example directory with `uv run --no-env-file --python 3.14 --locked python`. Use the same `replay` and `grade` functions as the runner to inspect the calls in order.

```python
from grading import CASES, grade, replay

case = next(c for c in CASES if c["name"] == "consumer-price-index")
for label in ("codex", "codex-guided"):
    trace = replay(label)[case["name"]]
    print(label, grade(case, trace))
    for call in trace.calls:
        if call["name"] == "resolve":
            row = call["result"]["results"][0]
            print("resolve", row["indicator"], row["candidates"])
        else:
            print(call["name"], call["arguments"]["series_ids"])
```

```text
codex unexpected fetch
resolve U.S. Consumer Price Index for All Urban Consumers, all items, not seasonally adjusted []
resolve CPI-U all items US city average []
fetch_bls_data ['CUUR0000SA0']
resolve consumer price index []
resolve CPI all items []
resolve CPI []
resolve inflation []
codex-guided PASS
resolve consumer price index []
```

The first two lookups both returned empty lists. The third call requested a series anyway, and the fixture returned `unknown series`. The grader stops at that first violation. The trace still shows four more lookups. The guided run stopped after one empty lookup.

## Compare fresh runs

This optional step **incurs API charges**. It uses `gpt-6-luna` for both paths and sends the five questions and synthetic tool results to OpenAI. Install [Codex CLI](https://developers.openai.com/codex/cli/) with local plugin support on your `PATH` and set `OPENAI_API_KEY` securely in your shell. The script ignores local `.env` files. Use a clean shell with the standard OpenAI API endpoint.

Check that `codex plugin add --help` and `codex exec --help` work. The runner needs `--no-subagents`, `--ephemeral`, `--web-search disabled` and JSON events with structured MCP results. Review [the plugin](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/marketplace/plugins/bls/.codex-plugin/plugin.json) and [server](server.py) before running. MCP tools execute local code outside the model's read-only workspace.

From the same example directory, start the comparison. It allows up to 25 standalone Responses requests and ten separate Codex turns, each of which may use several requests. The runner uses a temporary Codex home for each turn and removes it on exit. It prints scores without saving new traces.

```bash
uv run --no-env-file --python 3.14 --locked python evaluate.py --live
```

A completed evaluation exits successfully even when some cases fail. Live scores can vary. A failed connection, incompatible CLI, incomplete turn, missing suite-wide tool traffic or step limit stops the run. If it stops, check key access, the CLI flags and the local tests before retrying. Retrying starts the entire paid comparison again. The runner never substitutes a recording for a live result.

Compare the failed questions across runs. A five-case score can change by 20 percentage points when one question changes. The original authors also ran a separate 108-question production benchmark three times. Pass rates ranged from 86% to 89%, yet 23 questions changed verdict at least once. That study used an answer rubric and a larger connector. The [original study](https://github.com/openai/openai-cookbook/blob/b5521a531be298393de15fc74f814ae0330b5c1d/examples/partners/harness_aware_plugin_evals/harness_aware_plugin_evals.ipynb) includes the methodology and the historical model comparisons.

Use direct checks after changing the resolver, the standalone loop when refining policy, and the actual target product when deciding whether to release. A green Codex result only covers the Codex harness you tested. Repeat the important cases on each surface where people will use the plugin.

## Change the experiment

- Edit [the cases](https://github.com/openai/openai-cookbook/blob/main/examples/partners/harness_aware_plugin_evals/cases.json) to set the expected top series for each indicator. One winner permits one fetch. A tie or empty list forbids any fetch.
- Update [the fixture](server.py) and [the grader](grading.py) together when adapting to a different domain. The gap check recognizes CPI terms in this dataset. [The entry point](evaluate.py) and [Codex adapter](codex_plugin.py) share one model setting.
- Keep the original Promptfoo recordings with their original case names and queries. Replay rejects missing, duplicate or mismatched cases.

CI runs the offline tests, including two real stdio sessions. Run the same checks from the example directory.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s tests -t . -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

Use this example with the [plugin guide](https://developers.openai.com/plugins/build/plugins) to diagnose why a working resolver can still produce an incorrect tool call. Rerun the offline suite and paid comparison after a model, SDK, CLI or tool change. Compare failures by case before updating the example.

## Contributors

OpenAI and [deepsense.ai](https://deepsense.ai/) collaborated on this example. The deepsense.ai team built and evaluated the BLS connector.

- [Maciej Domagała](https://www.linkedin.com/in/macdomagala/)
- [Łukasz Dragan](https://www.linkedin.com/in/%C5%82ukasz-d-a22b3986/)
- [Michał Rdzany](https://www.linkedin.com/in/micha%C5%82-rdzany-85567a225/)
- [Danny Wigg](https://www.linkedin.com/in/dannywigg/)
