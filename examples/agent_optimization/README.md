# Compare customer support agents

Compare a full record, a smaller record, and a route that tries a smaller model on eligible orders. Find failures before accepting savings. The [walkthrough](optimizing_agents_for_cost_and_quality.md) applies the [cost optimization guide](https://developers.openai.com/api/docs/guides/cost-optimization) to a read-only support tool.

## Replay the measurements

Use [uv](https://docs.astral.sh/uv/) and Python 3.14. [requirements.txt](requirements.txt) pins the OpenAI Python SDK and Pydantic. The first run installs dependencies. From a Cookbook checkout, run these commands.

```bash
cd examples/agent_optimization
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python compare.py --out outputs/replay
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_support.py -v
```

Neither command needs an API key. The replay reads [measurements.jsonl](measurements.jsonl), a snapshot from December 23, 2026. It contains usage counts, elapsed times, proposed action types, and pass flags. It excludes replies and grader explanations. The replay recomputes costs and checks actions against [expected.json](expected.json) without running either model.

Open `outputs/replay/summary.json`. Expect ten tickets and 60 requests in the recorded experiment. In the replay, 10 full-record replies passed both checks, compared with 9 compact replies and 8 routed replies. The experiment cost estimate includes grading. The three profile totals exclude it. Use a new output directory each time. The script refuses to overwrite an earlier run.

## Run the live experiment

Set `OPENAI_API_KEY` for a project with access to `gpt-6.3-astra` and `gpt-6-luna`. Check the standard short-context [prices](https://developers.openai.com/api/docs/pricing) against `RATES` in [evaluation.py](evaluation.py) before running. A complete experiment makes **60 paid Responses API requests**. Each request caps output at 1,536 tokens. The script sends synthetic messages, the fictional store policy, order evidence, and draft replies for grading. It uses `store=False`. Its only tool reads a local record. It cannot issue refunds, change accounts, submit a Batch job, or contact customers.

Keep the generated files private. Remove the output directory after review. A failure can leave partial results and billable requests. Automatic retries are off. If the run stops, check model access, rate limits, and the last completed ticket. A fresh run repeats the requests.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python compare.py --live --out outputs/live
```

Expect `summary.json` only after every ticket and every grade completes. A completed experiment can show failing replies. Inspect each failure before accepting an optimization.

- `measurements.jsonl` contains one row per ticket. The `routed` profile reuses `compact` for the five tickets that stay on the larger model.
- `qa.jsonl` holds a local Batch request per ticket. Parse `body.input` as JSON to see anonymous drafts and evidence. The live run already pays for synchronous grading.
- `reviews.jsonl` maps the labels back to profiles and records grader reasons. Match `ticket_id` to the part after `qa-` in `custom_id`.

Read [support.py](support.py) for the policy and routing rule, [live_api.py](live_api.py) for the tool and grader, and [compare.py](compare.py) for the entry point. The scenario covers ten fixtures only. Validate identity and order access in your own system before retrieving customer data.

## Maintenance

This candidate needs a maintainer and review date. CI runs the replay, error cases and Ruff. Repeat the experiment after changing models, SDKs, routing, policy, or fixtures. Review usage and prices before updating the snapshot. Keep only the measurements file, update the walkthrough and tests together, and replace links if the sample retires.
