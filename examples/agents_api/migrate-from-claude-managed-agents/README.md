# Migrate from Claude Managed Agents to the OpenAI Agents API

A customer asks about order A104, then asks which order they mentioned. The assistant gives two correct answers. Did it remember the order or query your database twice?

The [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/migrate-from-claude-managed-agents/orders.py) checks both the answers and the calls to your order service. You'll reuse the lookup function and its access checks, translate the tool schema, and run two turns in a single [OpenAI Agents API session](https://developers.openai.com/api/docs/guides/agents-api/overview).

If your application runs its own agent loop with the Claude Agent SDK, follow the [Agents SDK migration guide](https://developers.openai.com/cookbook/examples/agents_sdk/migrate-from-claude-agent-sdk/readme) instead.

## Establish the Claude baseline

Start with an example conversation from your existing assistant. Record the questions, answers, authorized orders and tool requests for each turn. Use fictional data for this exercise.

| Question | Expected answer | Expected calls to `lookup_order` |
| --- | --- | --- |
| What is the status of order A104? | `shipped` | One call with `{"order_id":"A104"}` |
| Which order did I ask about? | `A104` | None |

These are the expected results for the fixture. You can use them without a Claude account. The [original Claude example](https://github.com/openai/openai-cookbook/blob/4daef606756d479637819cfabd4fe913684fcadd/examples/agents_api/migrate-from-claude-managed-agents/README.md#establish-the-claude-baseline) shows how to collect your own baseline. It also demonstrates why a late `requires_action` notification on Claude doesn't mean the answer is ready. Wait for the turn to finish and check the reply.

In the original Claude event loop, the request arrives as `agent.custom_tool_use`. This excerpt shows how the application matches its reply to that request. The original lookup helper takes the tool name and arguments separately.

```python
for event in stream:
    if event.type == "agent.custom_tool_use":
        record = lookup_order(event.name, event.input)
        calls.append(record["order_id"])
        # Use the tool request's event ID to match this result to the call.
        result = {
            "type": "user.custom_tool_result",
            "custom_tool_use_id": event.id,
            "content": [{"type": "text", "text": json.dumps(record)}],
        }
        sessions.events.send(sid, events=[result])
```

With the Agents API, the Python SDK handles this exchange when you register a function in `tool_handlers`. Keep the order lookup in your application.

## Run the local check

From the root of your Cookbook checkout, change to the example directory. Run the remaining commands there. Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```bash
cd examples/agents_api/migrate-from-claude-managed-agents
python3 orders.py
```

The script checks that the local fixture returns `shipped` for A104. This first command uses the Python standard library and makes no network requests.

```text
Local fixture: A104 is shipped. No model ran.
```

### Define the order lookup

The two definitions of `lookup_order` share the same argument schema. Here is how the Claude definition maps to the function in `orders.py`. You can try this comparison locally in Python from the example directory.

```python
from orders import ORDER_TOOL, lookup_order

CLAUDE_TOOL = {
    "type": "custom",
    "name": ORDER_TOOL["name"],
    "description": ORDER_TOOL["description"],
    "input_schema": ORDER_TOOL["parameters"],
}
print(CLAUDE_TOOL["type"], CLAUDE_TOOL["name"])
print(ORDER_TOOL["type"], ORDER_TOOL["name"])
print(lookup_order({"order_id": "A104"}))
```

```text
custom lookup_order
function lookup_order
{'order_id': 'A104', 'status': 'shipped'}
```

### Match each result to the right call

Next, replay fictional events through the Python SDK. This command installs the pinned SDK and runs the [tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/migrate-from-claude-managed-agents/test_orders.py) without an API key.

```bash
uv run --no-env-file --python 3.12 --locked python -m unittest discover -s . -p test_orders.py -v
```

The replay sends two notifications for one tool call. The test checks that the SDK submits one result with the original turn and call IDs. It also checks that an early answer followed by a failure, cancellation or disconnect can't pass.

In the test, `tool` is the request body the SDK sent back. Unpacking a single event makes the test fail if the SDK sent two results together. The test also checks the full request sequence for extra submissions.

```python
(sent,) = tool["events"]
self.assertEqual((sent["turn_id"], sent["call_id"]), ("turn_1", "call_1"))
self.assertTrue(sent["success"])
self.assertEqual(json.loads(sent["output"]), {"order_id": "A104", "status": "shipped"})
```

## Map calls from Claude Managed Agents to the OpenAI Agents API

| What your application does | Claude Managed Agents | OpenAI Agents API |
| --- | --- | --- |
| Configure the assistant | Create an agent with `system` | Supply `agent` with `instructions` inline, or use a [saved agent](https://developers.openai.com/api/docs/guides/agents-api/configuration) by ID. |
| Describe a tool | `custom` with `input_schema` | Use `function` with the same JSON Schema in `parameters`. |
| Start the conversation | Create a session with `environment_id` and send a user message | Call `client.beta.agents.sessions.create` with the first question in `input`. Use `environment={"type": "none"}` for an application lookup. |
| Run the lookup | Read `input` from `agent.custom_tool_use` | Register `lookup_order` in `tool_handlers`. The SDK passes the arguments to your function. |
| Match a tool result | Send `user.custom_tool_result` with `custom_tool_use_id` | The SDK sends `agent.session.input.tool_result` with `turn_id` and `call_id`. |
| Read the answer | Check `agent.message` and the stop reason | Use `get_final_result()` to collect the completed main turn. |
| Continue the conversation | Send another `user.message` | Call `sessions.stream` with the same session ID and the next question. |
| Interrupt work | Send `user.interrupt` | Send `agent.session.input.cancel` through `sessions.events.create`. |

### Keep authorization in the lookup

The model supplies one string, `order_id`. In this example, `ORDERS` represents the records the signed-in customer can read. In your application, derive the customer's identity from the authenticated request and query only that customer's orders. Reject extra fields. Return the same error for an unknown order and another customer's order.

The SDK handles [function calls](https://developers.openai.com/api/docs/guides/agents-api/tools/functions) while you consume the stream. If you work directly with events, inspect `session.required_actions` on `agent.session.requires_action`. Use both IDs from each pending call to route its result. For webhooks, listen for [`agent.session.action_required`](https://developers.openai.com/api/docs/guides/agents-api/sessions/webhooks).

### Start an OpenAI session

In the live path, `sessions` is `client.beta.agents.sessions`. These excerpts from `orders.py` show the two sides of the call. First, `run_orders` registers a handler that checks the order and records each lookup. Rejecting a second call makes an unnecessary lookup visible even when the answer is correct.

```python
lookups = []


def lookup(args):
    if lookups:
        raise ValueError("No additional lookup allowed.")
    result = lookup_order(args)
    lookups.append(result["order_id"])
    return result


agent = {
    "model": model,
    "instructions": (
        "Call lookup_order once for a status. Reply with only the status. "
        "Use history for the follow-up. Never guess a missing order."
    ),
    "tools": [ORDER_TOOL],
}
```

The `session` helper opens the stream. Here `question` is `QUESTIONS[0]` and `tool_handlers` is `{"lookup_order": lookup}`. Save the session ID as soon as it arrives so you can clean up after a disconnect. The helper initializes `sid` to `None`, wraps this block in a `try` and attempts cleanup in `finally`. Run the paid example below to exercise these excerpts together.

```python
with sessions.create(
    agent=agent,
    environment=environment or {"type": "none"},
    input=question,
    stream=True,
    spend_control={"limit": 100},
    expires_after={"anchor": "last_active_at", "minutes": 15},
    tool_handlers=tool_handlers,
).with_result_collection() as stream:
    for event in stream:
        if event.type == "agent.session.created":
            sid = event.session.id
            break
        if event.type == "agent.session.turn.created":
            sid = event.session_id
            break
    if not sid:
        raise MigrationError(
            "No session ID received. Check the project before retrying."
        )
    first = stream.get_final_result()
```

### Keep both turns in one session

```mermaid openai
---
title: One session, two turns
---
sequenceDiagram
    accTitle: One session, two turns
    accDescr: The application looks up A104 once and sends the result to the Agents API with the turn and call IDs. The assistant replies "shipped" and answers the follow-up with "A104" in the same session without another lookup.
    participant API as OpenAI Agents API
    participant App as Your application
    participant Orders as Order service
    properties API: {"icon":"openai"}
    properties App: {"icon":"code"}
    properties Orders: {"icon":"cube","accent":"green"}

    Note over API,Orders: Turn 1 · Start a session
    App->>API: Has order A104 shipped?
    API->>App: requires_action
    App->>Orders: lookup_order("A104")
    Orders->>App: shipped
    App->>API: tool_result(turn_id, call_id)
    API->>App: shipped

    Note over API,Orders: Turn 2 · Continue in the same session
    App->>API: Which order was that?
    Note over Orders: No lookup
    API->>App: A104
```

1. In `orders.py`, `session` starts a stream with the first question. It enables result collection before reading events, then saves the session ID for cleanup.
2. `run_orders` checks that the application looked up A104 once and the reply was `shipped`. The second question has no order ID in it.
3. `sessions.stream` checks that the session is idle and subscribes before sending the follow-up. Use one writer per session. Sending input during an active turn can steer that turn instead of starting another.
4. The script requires a new turn ID, the same session ID and the answer `A104`. It checks the [saved items](https://developers.openai.com/api/docs/guides/agents-api/sessions/events) for exactly one completed function call across both turns.

Here is the part of `run_orders` that connects the two turns. Only the first question names A104.

```python
with session(
    sessions,
    agent=agent,
    question=QUESTIONS[0],
    tool_handlers={"lookup_order": lookup},
) as first:
    check_order(first.output_text, lookups)
    # Subscribe before submitting the second question in this same idle session.
    with sessions.stream(first.session_id, input=QUESTIONS[1]) as stream:
        second = stream.get_final_result()
    if second.session_id != first.session_id or second.turn_id == first.turn_id:
        raise MigrationError("Expected a new turn in the original session.")
```

## Run the migrated assistant

Set `OPENAI_API_KEY` in your shell to an [application API key](https://developers.openai.com/api/docs/guides/agents-api/quickstart) with `api.agents.read`, `api.agents.write` and `api.responses.write`. The default model is `gpt-6.3-astra`. Use `OPENAI_MODEL` to select another supported model your project can access.

Each `--live` command creates **one billable OpenAI session** and runs only the named example. The script requests a $1 session budget and a 15-minute inactivity timeout. [Budget checks](https://developers.openai.com/api/docs/guides/agents-api/sessions/manage) can lag behind usage, so charges can exceed $1. The script attempts to delete the session after each run, including when a check fails.

```bash
uv run --no-env-file --python 3.12 --locked python orders.py --live orders
```

A passing run prints the result of both turns.

```text
Turn 1: shipped (one lookup). Turn 2: A104 (no lookup).
```

If the assistant gives a different answer or the saved calls don't match the baseline, the command exits with an error.

If the connection drops, check session state before you retry. A new run creates a new session. If cleanup fails, use the reported ID to inspect and delete the session. If you never received an ID, check recent sessions in the project.

## Choose where files and tools run

The order lookup runs in your application. What changes if a customer sends a CSV? This optional command starts a billable [OpenAI-hosted sandbox](https://developers.openai.com/api/docs/guides/agents-api/environments/openai-hosted) with outbound network access disabled.

```bash
uv run --no-env-file --python 3.12 --locked python orders.py --live csv
```

The script supplies a fictional `/workspace/orders.csv` with a fresh reference that appears only in the file. The agent must return both the status and that reference. Guessing `shipped` alone fails.

Keep different customers in isolated workspaces. If you [prepare workspaces in advance](https://developers.openai.com/api/docs/guides/agents-api/environments/prewarmed), remember that sessions can share files and processes. To run commands on your infrastructure, connect a [self-hosted executor](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted). Export any [artifacts](https://developers.openai.com/api/docs/guides/agents-api/environments/files) you need before cleanup.

## Migrating a multi-agent workflow

Can the customer change the shipping address? When can they return the item? The [original multi-agent example](https://github.com/openai/openai-cookbook/blob/4daef606756d479637819cfabd4fe913684fcadd/examples/agents_api/migrate-from-claude-managed-agents/README.md#migrating-a-multi-agent-workflow) delegates the questions to separate reviewers. [OpenAI subagents](https://developers.openai.com/api/docs/guides/agents-api/multi-agent) can't call function tools directly. Look up the order once in your application and share only its status.

```bash
uv run --no-env-file --python 3.12 --locked python orders.py --live policies
```

This optional run uses a coordinator and two subagents. Setting `max_concurrent_subagents` to two limits concurrency without guaranteeing delegation. The script lists the subagents and checks that two distinct reviewers each completed their latest turn. It also checks the coordinator's decision. A104 has already shipped, so the customer can't change the address. The 30-day return window starts on delivery.

## Move existing conversations

- Route a small share of new conversations to OpenAI first. Store the provider and session ID with your own conversation ID. Let active conversations finish on the original provider when possible.
- If you switch mid-conversation, resolve pending actions first. Carry over only the context your retention policy permits. For A104, pass the authorized order ID and look up the current status again.
- In production, save tool results before submitting them. After a disconnect, retrieve the session and reconcile pending calls with your records. Verify the outcome of a write such as a refund before attempting it again.
- Recheck [MCP connections](https://developers.openai.com/api/docs/guides/agents-api/tools/mcp), [credentials](https://developers.openai.com/api/docs/guides/agents-api/tools/vaults), [approvals](https://developers.openai.com/api/docs/guides/agents-api/sessions/approvals), [plugins](https://developers.openai.com/api/docs/guides/agents-api/tools/plugins) and [access to memory](https://developers.openai.com/api/docs/guides/agents-api/sessions/memory-and-history). Test denied access as well as success.
- Compare tool arguments, answers, latency and cost per successful task on both platforms. Include failure cases from your application before expanding traffic.
