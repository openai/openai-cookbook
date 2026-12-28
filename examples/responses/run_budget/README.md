# Spending controller for the Responses API

[controller.py](controller.py) checks the budget before each attempt to draft a support reply. It never sends a reply to a customer. For the calculations and implementation, see [Build a per-run spending controller with the Responses API](https://developers.openai.com/cookbook/articles/per_run_spending_controller_responses_api).

## Run offline

From the root of a [Cookbook checkout](https://github.com/openai/openai-cookbook), use [uv](https://docs.astral.sh/uv/) to run both cases. The first run may download Python 3.14 and the locked dependencies. Neither command needs an API key. If an older version of uv asks to update the lockfile on a clean checkout, upgrade uv and try again.

```bash
cd examples/responses/run_budget
uv run --no-env-file --python 3.14 --locked python controller.py
uv run --no-env-file --python 3.14 --locked python controller.py --budget-usd 0.0246
```

Both runs print `"mode": "fixture"` and end with `"pending_usd": "0"`. The default $0.02 budget blocks the second draft after $0.01 in estimated spend. At $0.0246, `second_request` is `"completed"` and `spent_usd` is `"0.02"`.

Use `--budget-usd` with a positive dollar amount and up to seven decimal places. Below $0.0146, even the first reservation fails, so `reply` is `null` and `second_request` is `"skipped"`. Custom budgets are available only offline.

## Check a live request

Stay in `examples/responses/run_budget` for the remaining commands.

Check [API pricing](https://developers.openai.com/api/docs/pricing) against `STANDARD` in the script before using `--confirm-rates`. The sample uses `gpt-6.3-astra` on the default tier. The controller uses the [30-minute cache-write rate](https://developers.openai.com/api/docs/guides/prompt-caching) as its highest input price when reserving funds. The fictional ticket is below the caching threshold, so expect ordinary input charges.

On December 23, 2026, the corresponding prices in USD per million tokens were $8 for ordinary input, $0.40 for cached input, $10 for cache writes, and $40 for output. If your rates differ, skip the live command until you've updated the card and tests. The flag records your confirmation for this invocation only. The script doesn't fetch prices.

Set `OPENAI_API_KEY` in your environment. The live command sends the fictional ticket for a token count and makes one paid generation with at most 100 counted input tokens and 256 output tokens. At these rates the reservation is at most $0.01124. This estimate excludes other costs and doesn't enforce an account spending limit.

If you use a SOCKS proxy, add `--with socksio` immediately before `python controller.py` in the live command.

```bash
uv run --no-env-file --python 3.14 --locked python controller.py --live --confirm-rates
```

Look for `mode` set to `live`, a reply mentioning ORD-42 and Friday, and `second_request` set to `blocked`. This run sets the budget to one maximum reservation. A second identical request can't fit after any positive spend. The offline example has different prices and usage.

If you see an error, check usage before you rerun the script. A timeout can leave a paid request in progress. Each invocation starts a fresh in-memory budget. The script creates no files or remote resources that require cleanup.

## Test and lint

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_controller.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

The sample is a candidate for ongoing maintenance. A maintainer and review date are pending. Recheck rates, cache accounting and model support when updating the SDK.
