# Retrieve historical facts from a knowledge graph

Find the company that launched EPYC, then compare the two long-term debt balances it had most recently reported at each of two dates. The [walkthrough](temporal_agents.md) explains why a query on October 23 and the same query on October 24 return different evidence. Use this example with the [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs) and [function calling guide](https://developers.openai.com/api/docs/guides/function-calling).

## Run locally

Start at the Cookbook root with Python 3.14 and [uv](https://docs.astral.sh/uv/). The first run installs the pinned [dependencies](requirements.txt). The default command uses reviewed facts and a fresh in-memory SQLite graph. It makes no model calls and never opens a database on disk.

```bash
cd examples/partners/temporal_agents_with_knowledge_graphs
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python temporal_agents.py
```

Check the two answers. The amounts are historical reported balances in USD millions. Square brackets refer to the [source excerpts](excerpts.json).

```text
2017-10-23 | EPYC → AMD [s3] | Q1 2017 1,410 [s1] → Q2 2017 1,380 [s4] | change -30
2017-10-24 | EPYC → AMD [s3] | Q2 2017 1,380 [s4] → Q3 2017 1,360 [s6] | change -20
```

## Try live extraction and tool calls

The next command sends all six public excerpts, their source metadata, the two questions and the lookup results to OpenAI. It **incurs API charges**. Use a project key with access to `gpt-6-luna`. Set `OPENAI_API_KEY` securely in your shell. The example makes up to seven Responses API requests with SDK retries disabled and `store=False`. Each rerun starts over. No remote files, local database or cleanup step are required.

From the same directory, run the following command.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python temporal_agents.py --live
```

Expect the same two answers. The live command stops if extraction differs from the reviewed labels, a tool argument is unexpected or a citation is wrong. A stopped run can still cost money. Check access, compare the source excerpts with the labels and rerun the offline tests before trying again. Never paste keys or raw provider logs into an issue.

## Inspect the evidence

- [excerpts.json](excerpts.json) contains short passages from four of the original [earnings call transcripts](https://huggingface.co/datasets/jlh-ibm/earnings_call). The `transcript` number matches the filename in the [historical snapshot](https://github.com/openai/openai-cookbook/tree/b5521a531be298393de15fc74f814ae0330b5c1d/examples/partners/temporal_agents_with_knowledge_graphs/transcripts). Keep the historical serialized files out of the runtime. The sample reads only JSON.
- [expected.json](expected.json) holds one reviewed label per excerpt. These labels drive the local run and check live extraction. The model never receives this file.
- [graph.py](graph.py) stores the two relationships and applies a date cutoff to each lookup. [temporal_agents.py](temporal_agents.py) handles the fixed questions, API calls and arithmetic. This small exercise uses report dates with day precision. It does not reconstruct intraday release times or restatements.

## Test and maintain

CI runs the offline [tests](test_temporal_agents.py), Ruff lint and formatting. You can run the same checks here.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_temporal_agents.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

This candidate needs an agreed maintainer and review date. Repeat the offline tests and live comparison after changing the model, SDK, statements or extraction schema. Review updated facts against their sources before changing any expected result.
