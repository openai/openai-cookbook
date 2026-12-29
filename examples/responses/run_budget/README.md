# Build a per-run spending controller with the Responses API

A support agent has $0.02 to spend on model tokens for one ticket. Its first draft costs $0.01. Can it afford to try again?

The next draft could cost up to $0.0146. The remaining cent won't cover it. To make that decision **before sending the request**, reserve the maximum estimated cost. When the response arrives, record the cost of the reported usage and release the rest.

[Platform spend limits](https://developers.openai.com/api/docs/guides/spend-limits) apply to an organization, project or API key over a month. Here, your application gives each ticket its own budget across requests.

## Run offline

From the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), run the [Python controller](controller.py) with a current version of [uv](https://docs.astral.sh/uv/). The first run may download Python 3.14 and the locked dependencies. The example replays a fictional reply and usage data. It needs no API key and sends nothing to a customer.

```bash
cd examples/responses/run_budget
uv run --no-env-file --python 3.14 --locked python controller.py
```

Look for `"second_request": "blocked"`. The controller reserved $0.0146 for the first draft, recorded $0.01 in estimated spend and released $0.0046. That leaves $0.01 available and nothing pending.

![The first draft leaves one cent, less than the $0.0146 required for another reservation.](../../../images/per_run_spending_controller/support_ticket.svg)

Now give the ticket exactly enough for the first draft's cost plus the next reservation. Stay in `examples/responses/run_budget`.

```bash
uv run --no-env-file --python 3.14 --locked python controller.py --budget-usd 0.0246
```

| Starting budget | Available after the first draft | `second_request` | Final `spent_usd` |
| ---: | ---: | --- | ---: |
| $0.0200 | $0.0100 | `blocked` | `"0.01"` |
| $0.0245 | $0.0145 | `blocked` | `"0.01"` |
| $0.0246 | $0.0146 | `completed` | `"0.02"` |

Both offline drafts happen to cost one cent each. The controller only learns that **after** each draft finishes. Try `--budget-usd 0.0245` to see how a difference of $0.0001 changes the decision.

Both runs print `"mode": "fixture"` and end with `"pending_usd": "0"`. The default $0.02 budget blocks the second draft after $0.01 in estimated spend. At $0.0246, `second_request` is `"completed"` and `spent_usd` is `"0.02"`.

Use `--budget-usd` with a positive dollar amount and up to seven decimal places. Below $0.0146, even the first reservation fails, so `reply` is `null` and `second_request` is `"skipped"`. Custom budgets are available only offline.

## Estimate what a Responses API request could cost

![Count the input, reserve funds if the request fits, call the model, then record usage.](../../../images/per_run_spending_controller/decision_flow.svg)

You can [count the input tokens](https://developers.openai.com/api/docs/guides/token-counting) in advance and set an output limit. The price of an input token depends on whether the model reads it from cache, writes it to cache or processes it at the ordinary rate. For a conservative estimate, use the highest applicable input price for every input token.

The offline example uses these fictional prices.

| Token type | USD per million tokens |
| --- | ---: |
| Ordinary input | $4.00 |
| Cached input | $2.00 |
| Cache writes | $8.00 |
| Output | $20.00 |

For 1,200 input tokens and up to 250 output tokens, `RateCard.ceiling` computes the reservation.

```text
(1,200 × $8 + 250 × $20) / 1,000,000 = $0.0146
```

## Reserve funds before calling the model

To inspect the first draft step by step, start Python in the sample directory and run the next two Python blocks in the same session.

```bash
uv run --no-env-file --python 3.14 --locked python
```

Create one `RunBudget` per ticket and reuse it for every attempt. The controller uses `Fraction` to compare dollar amounts exactly, including at the $0.0246 boundary.

```python
from fractions import Fraction

from controller import EXAMPLE, RunBudget, dollars

budget = RunBudget(Fraction("0.02"))
reservation = EXAMPLE.ceiling(1200)
hold = budget.reserve(reservation)
print(dollars(budget.pending))  # 0.0146
```

`reserve` checks whether **spent + pending + new reservation** exceeds the budget. If it does, `reserve` raises `BudgetExceeded` before the model call. Otherwise, it adds the reservation to `pending` and returns a handle. A lock keeps two requests in the same process from reserving the same money.

## Settle the reservation from usage

Use the offline response to see how the balance changes. The handle ties the reported cost to the reservation so you can settle it only once.

```python
from controller import OfflineResponses, actual_cost

reply = OfflineResponses().create()
cost = actual_cost(reply.usage, EXAMPLE)
budget.settle(hold, cost)
available = budget.maximum - budget.spent - budget.pending
print(dollars(budget.spent), dollars(budget.pending), dollars(available))
# 0.01 0 0.01
print(available >= reservation)  # False
```

Of the 1,200 input tokens, 400 came from cache and 500 were cache writes. That leaves 300 at the ordinary rate. The 200 output tokens already include reasoning tokens, so count them once.

```text
(300 × $4 + 400 × $2 + 500 × $8 + 200 × $20) / 1,000,000 = $0.01
```

The comparison shows why the second draft gets blocked. In your application, always call `reserve` for the next attempt. A separate balance check could go stale while another request reserves funds.

## Connect the controller to the Responses API

The [live example](#check-a-live-request) uses a separate rate card, `STANDARD`. Before making a paid request, check its [model](https://developers.openai.com/api/docs/models/gpt-6.3-astra), [pricing](https://developers.openai.com/api/docs/pricing) and [cache lifetime](https://developers.openai.com/api/docs/guides/prompt-caching). The live command requires `OPENAI_API_KEY` and explicit rate confirmation. It sets the budget to one maximum reservation and makes at most one paid generation. The `--budget-usd` option works only offline.

In this excerpt, `request(rates)` supplies the same model, input and reasoning settings to both calls. Pass `max_output_tokens` only when generating the reply, using the same limit you priced in the reservation. The controller creates its client with `max_retries=0` so an [automatic retry](https://github.com/openai/openai-python#retries) can't start a second generation under one reservation.

```python
responses = client.responses
count = responses.input_tokens.count(**request(rates)).input_tokens
hold = budget.reserve(rates.ceiling(count))
reply = responses.create(
    **request(rates),
    max_output_tokens=rates.output_limit,
    service_tier="default",
    store=False,
)
```

The two drafts have identical inputs, so the controller can reuse the count. If you ask for a revision and include the first draft in the next prompt, count the new input before reserving funds. Do the same whenever instructions, tools or history change.

## Handle a timeout without spending twice

If a request times out, the model may still finish it. Releasing its reservation immediately could let a retry spend the same money again.

- **Known cost.** Validate the model, service tier and usage, then settle the reservation. If the response is incomplete or contains no reply text, record the known cost and stop the run.
- **Unknown cost.** Keep the reservation pending, block new requests and reconcile usage before retrying. The [concurrency test](test_controller.py) shows how another request already in flight can still settle.

## Limits and other costs

The sample keeps balances in memory. A restart loses them. For multiple workers, store reservations and balances in a shared database. Check the balance and reserve funds in one transaction.

This example estimates model-token costs for synchronous, non-streaming text requests on the default tier. Hosted tools, storage, long contexts, regional pricing and account-specific charges need separate accounting. Review daily costs with the [Costs API](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs). See [data controls](https://developers.openai.com/api/docs/guides/your-data) for what `store=False` covers.

## Check a live request

Use `examples/responses/run_budget` for the remaining commands.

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
