# Recover from timeouts and empty searches in an Agents SDK tool

“Do I have any delayed orders?” A customer has one, shipped by Ground. Your app guesses Air from their last shipment. The first search times out. The second succeeds and returns an empty list.

Should the agent tell the customer there are no delayed orders? That depends on who chose Air. If the customer selected it, the empty list answers their question. If the app guessed it, you still need to check other carriers.

In this [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/tool_recovery/order_search.py), an OpenAI Agents SDK function tool makes that decision. One model turn can trigger up to three backend searches. The application receives a match, a confirmed empty result, or a signal to stop and get help.

## 1. Compare three searches

Start in the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook). Use [uv](https://docs.astral.sh/uv/) with Python 3.14. The first run downloads the locked dependencies. The demo uses synthetic orders and a scripted model that issues a real SDK tool call. It runs locally without an API key.

```bash
cd examples/agents_sdk/tool_recovery
uv run --no-env-file --python 3.14 --locked python order_search.py
```

```text
Air timed out -> Air empty -> any carrier matched => found ORDER-1001
Air timed out -> Air empty => no_match
Air timed out -> Air timed out -> Air empty => handoff
```

| Who chose Air? | What happened? | What can the app say? |
| --- | --- | --- |
| The app guessed | A third search without the guess found the Ground order. | “Order ORDER-1001 is delayed.” |
| The customer selected it | The second search answered the narrower question. | “I found no delayed orders shipped by Air.” |
| The app guessed | Two timeouts left only one attempt. The empty result still depended on the guess. | “I couldn’t verify that. I’ll need help checking.” |

The last two searches both end with an empty list. Only the second row justifies reporting no matches. The `handoff` result tells your application to arrange follow-up. The demo doesn't create a support ticket.

## 2. Separate the customer's choices from the app's guess

Build a fresh, immutable `Search` for each request. In a real app, get the account from the authenticated session and the required filters from the customer's confirmed selections. Here are the two requests in the demo.

```python
from order_search import Search

guessed = Search(account_id="ACCOUNT-001", status="delayed", inferred_carrier="Air")
requested = Search(account_id="ACCOUNT-001", status="delayed", requested_carrier="Air")
```

The [function tool](https://openai.github.io/openai-agents-python/tools/) exposes just `status`. The SDK supplies `Search` through `RunContextWrapper`. If the model requests another status, the tool stops before it calls the backend. An explicit carrier always wins, even when the app guessed the same carrier.

The tool passes the account, status and carrier to the backend as separate strings. The backend must authorize the read for the authenticated account. Checking the account on the way back can catch a misrouted response, but it can't establish ownership on its own.

## 3. Spend one budget on both kinds of retry

Follow `search_orders` in [order_search.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/tool_recovery/order_search.py). Each pass through the loop spends one attempt.

- **Timeout.** Wait briefly and repeat the same search. A timeout gives you no evidence that a filter was wrong.
- **Empty list.** Remove an inferred carrier once. If no guess remains, return `no_match`.
- **Matches.** Check the schema, account, status and active carrier of every record before returning any order IDs. One invalid row rejects the whole batch.
- **Other failure or exhausted budget.** Return `handoff` without exposing backend errors. Let caller cancellation propagate.

Each attempt uses a half-second timeout. Set a timeout in your database or HTTP client too. Python task cancellation needs the backend adapter to cooperate. Count any retries built into that client when you choose your total budget.

A single match answers **whether any order is delayed**. If the customer asks for **all** delayed orders, omit the guessed carrier from the start and read every page. A successful filtered search could still hide other orders.

## 4. Return the tool's result to the application

In `check_orders`, the agent requires a tool call and disables parallel calls. The tool also counts invocations so a duplicate call can't restart the retry loop. With `tool_use_behavior="stop_on_first_tool"`, the [SDK runner](https://developers.openai.com/api/docs/guides/agents/running-agents) stops after the tool runs.

The application reads the original Python `Result` from the SDK's `ToolCallOutputItem`. It requires exactly one invocation and one typed result. A model reply that looks like a successful search can't pass this check.

Run the [offline tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/tool_recovery/test_order_search.py) from the same directory.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_order_search.py -v
```

Try changing `inferred_carrier="Air"` to `requested_carrier="Air"` in the first test. The assertion fails because the tool now stops after the second attempt. Restore the guess to make the test pass again.

## 5. Optionally try a live model

Set `OPENAI_API_KEY` in your shell. This command makes a paid request to `gpt-6-luna` for the first scenario only. It sends the synthetic question, instructions and tool schema to OpenAI. The search still runs locally. The example disables SDK tracing and sets `store=False`.

```bash
uv run --no-env-file --python 3.14 --locked python order_search.py --live
```

Expect the first output line from step 1. The command exits with an error if the tool doesn't verify the expected order.

Keep this policy specific to reads. If a refund request times out, the refund may already have succeeded. Check its state and use an idempotency key before retrying a write.
