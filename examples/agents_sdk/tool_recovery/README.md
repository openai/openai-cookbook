# Recover from timeouts and empty searches in an Agents SDK tool

“Do I have any delayed orders?” The customer has one delayed order, shipped by Ground. Your app guesses Air based on their last shipment. The first search times out. The second returns an empty list for Air.

An empty list for Air tells you nothing about Ground. If the app guessed Air, try again without the guess. If the customer specifically asked about Air, keep that filter.

This example uses one OpenAI Agents SDK function tool to decide when to retry, when to report no matches, and when to ask for help. The model calls the tool once. The tool can search up to three times.

## 1. Run the three cases offline

From the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), run these commands with [uv](https://docs.astral.sh/uv/). On the first run, uv installs the locked dependencies and downloads Python 3.14 if needed. The demo uses the real SDK runner, a scripted model, and synthetic orders. You don't need an API key.

```bash
cd examples/agents_sdk/tool_recovery
uv run --no-env-file --python 3.14 --locked python order_search.py
```

Each output line shows one request. The arrows separate backend attempts.

```text
Air timed out -> Air empty -> any carrier matched => found ORDER-1001
Air timed out -> Air empty => no_match
Air timed out -> Air timed out -> Air empty => handoff
```

| Result | Why the tool stopped | What the app can tell the customer |
| --- | --- | --- |
| `found` | The app guessed Air. Removing the guess found the Ground order. | “ORDER-1001 is delayed.” |
| `no_match` | The customer selected Air. The second attempt checked exactly what they asked for. | “I found no delayed orders shipped by Air.” |
| `handoff` | The app guessed Air. After two timeouts, the last attempt checked only Air. | “I couldn’t verify whether you have any delayed orders.” |

The last two searches both returned an empty list. Only the customer’s Air filter made that a conclusive answer. A `handoff` tells your application to arrange follow-up. It doesn't transfer the conversation or open a support ticket.

## 2. Keep the customer's choices separate from guesses

In [order_search.py](order_search.py), the same carrier goes into a different field depending on who chose it.

```python
from order_search import Search

guessed = Search(account_id="ACCOUNT-001", status="delayed", inferred_carrier="Air")
requested = Search(account_id="ACCOUNT-001", status="delayed", requested_carrier="Air")
```

Build a fresh, immutable `Search` from the authenticated session and the customer's confirmed selections. If both carrier fields are set, `requested_carrier` takes precedence and stays in every attempt.

The SDK passes `Search` to the [function tool](https://openai.github.io/openai-agents-python/tools/) through `RunContextWrapper`. The only argument the model supplies is `status`. The tool checks it against the customer's selection before calling the backend.

## 3. Decide what to retry

Follow the loop in `search_orders`. Timeouts and empty results share the same three attempts.

- **Timeout.** If an attempt remains, pause briefly and retry with the same filters. A timeout tells you nothing about which filters matched.
- **Empty list.** If the carrier was a guess, remove it and retry if an attempt remains. If the customer chose the carrier or no carrier filter was active, return `no_match`.
- **One or more orders.** Validate every record against the schema, account, status, and active carrier. Return order IDs only if the entire batch passes.
- **Failure.** Return `handoff` for invalid data, other backend errors, or an exhausted budget without a verified answer.

The tool rejects replies that arrive after the half-second deadline for each attempt. A blocking call can still delay the event loop, so set a timeout in the database or HTTP client too. Count any retries that client makes toward your total budget.

Enforce account access at the data source. Checking the returned account can catch a routing error, but it can't prove ownership.

If the customer asks for **all** delayed orders, skip the carrier guess and read every page. A single match answers only whether **any** order is delayed.

## 4. Verify the result without another model turn

In `check_orders`, the agent requires a tool call and disables parallel calls. A second invocation can't restart the search budget. With `tool_use_behavior="stop_on_first_tool"`, the [SDK runner](https://developers.openai.com/api/docs/guides/agents/running-agents) stops after the tool runs.

The application reads the Python `Result` from `ToolCallOutputItem`. It requires exactly one invocation and one typed result, so model-generated text can't stand in for a search.

Run the [offline tests](test_order_search.py) from the same directory. They check the three demo results, mixed-account responses, cancellation, and attempts to bypass the tool.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_order_search.py -v
```

## 5. Try the first case with a live model (optional)

Set `OPENAI_API_KEY` in your shell. The following command makes a paid request to `gpt-6-luna`. It sends the synthetic question, instructions, and tool schema to OpenAI. The order search stays local. The example disables SDK tracing and sets `store=False`.

```bash
uv run --no-env-file --python 3.14 --locked python order_search.py --live
```

Expect only the first output line from step 1. The command exits with an error if the tool doesn't verify the expected order.

Keep this policy specific to reads. A refund can succeed even if its reply times out. Check its state before retrying and reuse the original idempotency key to avoid a duplicate refund.

## Maintenance

[@saptob-oai-7777](https://github.com/saptob-oai-7777) owns this example. Rerun the offline tests when the SDK changes. When changing the model, also check the live case and confirm it still makes one tool call.
