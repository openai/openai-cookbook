# Build a per-run spending controller with the Responses API

A support agent drafts a reply to ticket #4821. It has $0.02 to spend on model tokens. The first draft costs $0.01. Another could cost up to $0.0146. Should the agent try again?

Give the run its own budget and reserve the maximum estimated cost before each generation. In this example, the controller stops before it sends the second request. The numbers in this example are fictional.

Use the [runnable controller](https://github.com/openai/openai-cookbook/blob/main/examples/responses/run_budget/controller.py) to try the policy. It handles synchronous, non-streaming text requests on the default processing tier. It estimates model-token spend. Your final bill can include other charges.

## Estimate what a Responses API request could cost

Count the input tokens and set a limit on output tokens. Assume each input token could cost as much as the most expensive input category. The example uses these fictional prices.

| Token type | Example USD per million tokens |
| --- | ---: |
| Ordinary input | $4.00 |
| Cached input | $2.00 |
| Cache writes | $8.00 |
| Output | $20.00 |

For 1,200 input tokens and up to 250 output tokens, reserve $0.0146.

```text
(1,200 × $8 + 250 × $20) / 1,000,000 = $0.0146
```

![Count the input, reserve the maximum cost, run the model, and record the actual cost.](../images/per_run_spending_controller/decision_flow.svg)

## Keep each run within its budget

### Define the model and prices

Keep the model, token limits, and prices together. The script uses Python's `Fraction` type for exact arithmetic. Its offline command uses `EXAMPLE`. Its live command uses a separate `STANDARD` rate card.

Before running live, check [API pricing](https://developers.openai.com/api/docs/pricing), the [model guide](https://developers.openai.com/api/docs/models/gpt-6.3-astra), and the [cache lifetime](https://developers.openai.com/api/docs/guides/prompt-caching). A model change can affect all three.

### Track the run's budget

`RunBudget` tracks what the run has spent and what it's holding for requests in flight. A lock protects the balance check and reservation in one Python process. Each successful reservation returns a handle that you can settle only once.

```python
hold = budget.reserve(rates.ceiling(count))
```

If the reservation would take the run over budget, `reserve` raises `BudgetExceeded` before the model call. If the request times out, the service may still charge for it. The controller blocks further reservations and keeps the uncertain amount pending. Check usage before you start another run.

### Check the budget before each request

Use the same request fields to count tokens and to generate a reply. For example, the live path counts the fictional ticket with the model and reasoning setting it will use.

```python
count = client.responses.input_tokens.count(**request(rates)).input_tokens
```

The two proposed drafts use identical input, so this example can reuse the count. Recount whenever the input or settings change. If you add instructions, tools, or conversation history, include them in both requests and account for any additional charges.

After reserving funds, the controller calls `responses.create` with `store=False`, the default service tier, and the configured output limit. It disables [SDK retries](https://github.com/openai/openai-python#retries) so an automatic retry can't start a second generation under one reservation.

For a response with valid usage, settle the actual estimate and release the unused amount. If the model or tier differs from the rate card, or the usage can't be reconciled, stop the run. If the response is incomplete but the charge is known, record that charge and stop.

## Set a budget for a support ticket

The offline client reports 1,200 input tokens, including 400 cached tokens and 500 cache writes. That leaves 300 ordinary input tokens. The first draft used 200 output tokens. Reasoning tokens already count toward output.

```text
(300 × $4 + 400 × $2 + 500 × $8 + 200 × $20) / 1,000,000 = $0.01
```

![The first answer costs $0.01. The second reservation of $0.0146 exceeds the remaining $0.01.](../images/per_run_spending_controller/support_ticket.svg)

From the root of a Cookbook checkout with Python 3.14 and [uv](https://docs.astral.sh/uv/), run the offline example without credentials.

```bash
cd examples/responses/run_budget
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python controller.py
```

Check the JSON output. The first draft costs `"0.01"`, `pending_usd` returns to `"0"`, and `second_request` is `"blocked"`. You can inspect the [tests](https://github.com/openai/openai-cookbook/blob/main/examples/responses/run_budget/test_controller.py) to see how the controller handles concurrent requests and timeouts.

For a live run, follow the [README](https://github.com/openai/openai-cookbook/blob/main/examples/responses/run_budget/README.md) to check the current rates and set `OPENAI_API_KEY`. The live example counts the input and sets the budget to the maximum cost of one draft. It makes one paid generation. The second attempt uses the same reservation size and fails the budget check.

## Limits and other costs

A process restart discards the budget. For multiple workers, use a durable shared store that checks the balance and reserves funds atomically. Reconcile interrupted requests before releasing their reservations.

This example excludes hosted tools, storage, long contexts, regional pricing, non-default tiers, background work, and account-specific charges. Setting `store=False` doesn't guarantee Zero Data Retention. See [data controls](https://developers.openai.com/api/docs/guides/your-data).

Use [project spending limits](https://developers.openai.com/api/docs/guides/spend-limits) for broader controls. Review daily totals with the [Costs API](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs). Neither provides a reservation for a single task.
