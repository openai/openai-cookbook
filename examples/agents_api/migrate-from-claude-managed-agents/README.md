# Migrate from Claude Managed Agents to the OpenAI Agents API

## Overview

The [OpenAI Agents API](https://developers.openai.com/api/docs/guides/agents-api/overview) enables you to build **durable, cloud-based agents** powered by the Codex harness. With the Agents API, you choose the model and tools. OpenAI runs your agent and manages the session.

In this guide, we will migrate a Python order assistant from [Claude Managed Agents](https://platform.claude.com/docs/en/managed-agents/sessions). We will keep the lookup function with its existing access checks and JSON Schema. We will then verify that the assistant can answer a follow-up without querying the database again.

If you use the Claude Agent SDK to run the agent loop yourself, see the [Agents SDK migration guide](https://developers.openai.com/cookbook/examples/agents_sdk/migrate-from-claude-agent-sdk/readme).

## Architecture

To keep things focused, both examples use one agent per session and handle one turn at a time.

### Sessions and turns

A customer asks, “Has order A104 shipped?” The assistant looks up the order and replies. That exchange, including the lookup, makes up one **turn**.

A **session** keeps the conversation history across turns. If the customer then asks which order they discussed, the assistant can answer `A104` from that history.

![The application looks up A104 and sends the result to the Agents API with the turn and call IDs. The assistant answers the follow-up in the same session without another lookup.](assets/order-lookup-sequence.png)

*Figure 1. The order service receives one request across two turns.*

### Where tools run

The agent asks your application to run `lookup_order`. Your application checks the customer’s permissions before looking up the order and returning the result. Throughout this run, your database credentials stay in your application.

The OpenAI Agents API uses `turn_id` to identify the turn and `call_id` to identify the tool call within it. Claude Managed Agents uses `custom_tool_use_id` to match a result to a request.

### What you migrate

| Component | What changes |
| --- | --- |
| Agent settings | Choose a model and move the system prompt from `system` to `instructions`. |
| Custom tools | Reuse the Python function. Update the tool definition and result format. |
| Environment | Use `none` for this lookup. Add a sandbox for shell commands or files. |
| Conversation state | Store the provider and session ID alongside your own conversation ID. |

## Migration example: An order status assistant

We will ask the same two questions on both platforms and also count the lookups because the assistant could give two correct answers and still make an unnecessary call.

| Customer question | Expected answer | Order lookups |
| --- | --- | --- |
| What is the status of order A104? | `shipped` | One, for `A104` |
| Which order did I ask about? | `A104` | None |

### Setup

Run the examples in order with Python 3.11 or later. For your first run, leave `RUN_OPENAI` and `RUN_CLAUDE` set to `False`. The notebook replays simulated events using the Python standard library, so you won’t need API keys.

To use a live API, install its SDK in Jupyter and set your credentials outside the notebook. Note that live runs create resources and can incur charges.

- **OpenAI:** Run `%pip install openai==3.66.0` and set `RUN_OPENAI = True`. Set `OPENAI_API_KEY` to an [application API key](https://developers.openai.com/api/docs/guides/agents-api/quickstart) with `api.agents.read`, `api.agents.write`, and `api.responses.write`. The default model is `gpt-6-astra`. To use another [supported model](https://developers.openai.com/api/docs/guides/agents-api/configuration), set `OPENAI_MODEL`.
- **Anthropic:** Skip this setup if you already have baseline results. Otherwise, run `%pip install anthropic==2.15.0` and set `RUN_CLAUDE = True`. Set `ANTHROPIC_API_KEY`, `CLAUDE_MODEL`, and `CLAUDE_ENVIRONMENT_ID` for an isolated [Claude environment](https://platform.claude.com/docs/en/managed-agents/environments).

The SDKs add the beta headers automatically. For direct HTTP requests, use `OpenAI-Beta: agents=v1` for OpenAI and `anthropic-beta: managed-agents-2026-04-01` for Anthropic.

```python
import json
import os
import time

RUN_CLAUDE = False
RUN_OPENAI = False

QUESTIONS = (
    "What is the status of order A104? Reply with only the status.",
    "Which order did I ask about? Reply with only the order ID.",
)
INSTRUCTIONS = (
    "For order status, call lookup_order once and return only the status. "
    "If asked which order was discussed, use the conversation and return "
    "only the ID without a lookup. Never guess a missing order."
)
```

### Define the order lookup

We will use an `ORDERS` dictionary as a simple replacement for a fully built out order service. It contains only orders the signed-in customer can access. In production, you should determine the customer’s identity from the authenticated request as the model supplies only the order ID.

Define `ORDER_TOOL` once. Pass the schema as `parameters` to OpenAI and `input_schema` to Anthropic.

```python
ORDERS = {"A104": "shipped", "B205": "processing"}
ORDER_TOOL = {
    "name": "lookup_order",
    "description": "Read the current status of one order by its ID.",
    "parameters": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
        "additionalProperties": False,
    },
}

# OpenAI uses parameters directly. Anthropic expects input_schema.
CLAUDE_TOOL = {
    "type": "custom",
    "name": ORDER_TOOL["name"],
    "description": ORDER_TOOL["description"],
    "input_schema": ORDER_TOOL["parameters"],
}

OPENAI_TOOL = {"type": "function", **ORDER_TOOL}


def lookup_order(name, args):
    if name != ORDER_TOOL["name"] or not isinstance(args, dict):
        raise ValueError("Unsupported tool or arguments")
    if set(args) != {"order_id"} or not isinstance(args["order_id"], str):
        raise ValueError("Expected one string order_id")
    order_id = args["order_id"]
    if order_id not in ORDERS:
        raise ValueError("Order unavailable")
    return {"order_id": order_id, "status": ORDERS[order_id]}
```

The above schema works with both APIs, but make sure to check any provider-specific options before reusing your own schema.

## Establish the Claude baseline

Record the answers and tool calls from Claude Managed Agents as your baseline.

### Handle Claude events

Open the [Claude event stream](https://platform.claude.com/docs/en/managed-agents/events-and-streaming) before sending the question. Each event tells you what the agent is doing. When you receive `agent.custom_tool_use`, run the lookup and return the result with the event’s ID.

Claude can send `session.status_idle` with the stop reason `requires_action` even after you have returned the result. If you stop there, you may miss the answer. Wait for `end_turn` and check for a reply, since an interrupt can also end a turn.

```python
def claude_turn(sessions, sid, question):
    answers, calls = [], []
    content = [{"type": "text", "text": question}]
    with sessions.events.stream(sid) as stream:
        sessions.events.send(sid, events=[{"type": "user.message", "content": content}])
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
            elif event.type == "agent.message":
                answers.extend(b.text for b in event.content if b.type == "text")
            elif event.type in {"session.error", "session.status_terminated"}:
                raise RuntimeError(event.type)
            elif event.type == "session.status_idle" and event.stop_reason:
                reason = event.stop_reason.type
                if reason == "requires_action":
                    # Claude can report this after we've sent the tool result.
                    continue
                if reason == "end_turn" and answers:
                    return answers[-1].strip(), calls
                raise RuntimeError(f"Claude stopped without an answer ({reason})")

    raise RuntimeError("Stream closed early")
```

### Check both turns

Each call to `claude_turn` returns the answer and a list of the order IDs it looked up. We will use `check_pair` to verify both values on each platform.

Set `RUN_CLAUDE = True` to ask both questions in one [Claude session](https://platform.claude.com/docs/en/managed-agents/sessions), or leave it off for the offline tests.

```python
def check_pair(results):
    (status, lookups), follow_up = results
    assert (status.casefold(), lookups) == ("shipped", ["A104"]), results
    assert follow_up == ("A104", []), results
    print("Passed: shipped after one lookup, then A104 without a lookup.")


if RUN_CLAUDE:
    from anthropic import Anthropic

    with Anthropic(max_retries=0, timeout=60.0) as source:
        agent = source.beta.agents.create(
            name="Order assistant",
            model=os.environ["CLAUDE_MODEL"],
            system=INSTRUCTIONS,
            tools=[CLAUDE_TOOL],
        )
        sessions = source.beta.sessions
        baseline = sessions.create(
            agent=agent.id, environment_id=os.environ["CLAUDE_ENVIRONMENT_ID"]
        )
        print("Claude agent", agent.id, "session", baseline.id)
        check_pair([claude_turn(sessions, baseline.id, q) for q in QUESTIONS])
```

## Map calls from Claude Managed Agents to the OpenAI Agents API

Use this table to translate the Claude session and tool calls in your application.

| Claude Managed Agents | OpenAI Agents API | What to change |
| --- | --- | --- |
| `beta.agents.create` | Inline `agent` or `beta.agents.create` | Choose a model and move `system` to `instructions`. |
| `beta.sessions.create` | `beta.agents.sessions.create` | Replace `environment_id` with an `environment` configuration. |
| `custom` with `input_schema` | `function` with `parameters` | Keep validation and access checks in your application. |
| `sessions.events.send` with `user.message` | `sessions.events.create` with `agent.session.input.message` | Include the first question in `input` when creating the session. Send follow-ups as events. |
| `agent.custom_tool_use` with `input` | `agent.session.requires_action` with `session.required_actions` | Read `arguments` from each pending call. |
| `user.custom_tool_result` with `custom_tool_use_id` | `agent.session.input.tool_result` with `turn_id`, `call_id`, and `success` | Return both IDs from the pending call. |
| `agent.message` and the idle stop reason | `agent.session.turn.output_text.done` and the turn’s final event | Read the answer and check how the turn ended. |
| `user.interrupt` | `agent.session.input.cancel` | Cancel active work before starting a replacement task. |

### Start an OpenAI session

Pass the agent configuration directly to `sessions.create`. Since `lookup_order` runs in your application, you do not need an attached environment / sandbox and can keep the setup lightweight by setting `environment={"type": "none"}`. With this setting, you must include the first question in `input`. Set `stream=True` to receive events as the agent works.

```python
CONFIG = {
    "model": os.getenv("OPENAI_MODEL", "gpt-6-astra"),
    "instructions": INSTRUCTIONS,
    "tools": [OPENAI_TOOL],
}


def start_session(sessions, question):
    return sessions.create(
        agent=CONFIG, environment={"type": "none"}, input=question, stream=True
    )
```

To reuse a configuration, [save the agent](https://developers.openai.com/api/docs/guides/agents-api/configuration) once with `saved = client.beta.agents.create(**CONFIG)`. Pass `saved.id` to `start_saved_session`. Both approaches return a stream you can read with `read_turn`.

```python
def start_saved_session(client, agent_id, question):
    return client.beta.agents.sessions.create(
        agent_id=agent_id, environment={"type": "none"}, input=question, stream=True
    )
```

### Return a tool result

Find the [pending function call](https://developers.openai.com/api/docs/guides/agents-api/tools/functions) in `session.required_actions`. Copy its `turn_id` and `call_id` into the result. Return the order as a JSON string on success, or set `success=False` and include the error.

```python
def tool_result(call):
    result = {
        "type": "agent.session.input.tool_result",
        "turn_id": call.turn_id,
        "call_id": call.call_id,
    }
    try:
        record = lookup_order(call.name, call.arguments)
    except ValueError as exc:
        return {**result, "success": False, "error": str(exc)}
    return {**result, "success": True, "output": json.dumps(record)}
```

### Handle OpenAI events

For the first question, read the stream returned by `sessions.create`. For the follow-up, open the session stream **before** sending the message so you that don't miss the first event.

The text can arrive before the turn finishes, so the `read_turn` function keeps the last text it receives and waits for the turn to complete. It tracks call IDs to avoid repeating a lookup.

This example assumes a single agent and sequential turns. If you have subagents, filter events by the main agent’s `turn_id` so that a subagent’s reply does not end the loop. For replies with multiple messages or media types, inspect the [saved turn items](https://developers.openai.com/api/docs/guides/agents-api/sessions/events) instead.

```python
SESSION_ERRORS = {"error", "agent.session.budget_reached"}


def read_turn(sessions, stream):
    sid = answer = None
    # Keep one result per call ID, including failed lookups.
    calls = {}

    for event in stream:
        kind = event.type
        if kind == "agent.session.turn.created":
            # Use this session for tool results and the next question.
            sid = event.session_id
        elif kind == "agent.session.requires_action":
            for call in event.session.required_actions:
                if call.type != "function_call" or not sid:
                    raise RuntimeError("Unexpected action")
                # The same call can appear in more than one event.
                if call.call_id not in calls:
                    result = tool_result(call)
                    sessions.events.create(sid, events=[result])
                    calls[call.call_id] = result
        elif kind == "agent.session.turn.output_text.done":
            # The turn can still fail after the text arrives.
            answer = event.text.strip()
        elif kind == "agent.session.turn.completed":
            if not answer:
                raise RuntimeError("No answer")
            lookups = []
            for result in calls.values():
                if not result["success"]:
                    raise RuntimeError(result["error"])
                lookups.append(json.loads(result["output"])["order_id"])
            return sid, (answer, lookups)
        elif kind in SESSION_ERRORS or kind.endswith((".failed", ".cancelled")):
            raise RuntimeError(kind)

    raise RuntimeError("Stream closed early")


def openai_turn(sessions, sid, question):
    content = [{"type": "input_text", "text": question}]
    message = {
        "type": "agent.session.input.message",
        "input": [{"role": "user", "content": content}],
    }
    # Subscribe before sending the follow-up so we catch the first event.
    with sessions.events.stream(sid) as stream:
        sessions.events.create(sid, events=[message])
        _, result = read_turn(sessions, stream)
        return result
```

## Step-by-step migration

Start by replaying the same conversation through both event handlers. In step 3, we will check how the model responds in a live session.

### Step 1. Match each result to the right call

Simulate receiving the same notification twice. Your application should return one result with the original `turn_id` and `call_id`. As an edge case, an unknown order should return an error without exposing any order data.

```python
from contextlib import nullcontext
from types import SimpleNamespace as Obj
from unittest.mock import Mock


def order_call(order_id):
    return Obj(
        type="function_call", name="lookup_order", arguments={"order_id": order_id},
        turn_id="turn_1", call_id="call_1",
    )


def replay(text, *events):
    # nullcontext lets us use this list in the same "with" block as a live stream.
    return nullcontext([
        Obj(type="agent.session.turn.created", session_id="s1"),
        *events,
        Obj(type="agent.session.turn.output_text.done", text=text),
        Obj(type="agent.session.turn.completed"),
    ])


pending = Obj(
    type="agent.session.requires_action",
    session=Obj(required_actions=[order_call("A104")]),
)

mock = Mock()
# Repeat the same call ID to simulate a duplicate notification.
mock.create.return_value = replay("shipped", pending, pending)
# The follow-up uses a separate stream and needs no tool call.
mock.events.stream.return_value = replay("A104")

with start_session(mock, QUESTIONS[0]) as stream:
    sid, first = read_turn(mock, stream)

# Check that we sent one result with the IDs from the original call.
mock.events.create.assert_called_once()
sent = mock.events.create.call_args.kwargs["events"][0]
assert (sent["turn_id"], sent["call_id"]) == ("turn_1", "call_1")
assert json.loads(sent["output"]) == {"order_id": "A104", "status": "shipped"}

second = openai_turn(mock, sid, QUESTIONS[1])
check_pair([first, second])
bad = tool_result(order_call("unknown"))
assert not bad["success"] and "error" in bad and "output" not in bad
```

### Step 2. Compare the result with the Claude baseline

Replay the same conversation through the Claude handler. It should keep listening after the late `requires_action` notification and return the same order data as in step 1.

```python
def claude_replay(text, *events):
    message = Obj(type="agent.message", content=[Obj(type="text", text=text)])
    end = Obj(type="session.status_idle", stop_reason=Obj(type="end_turn"))
    return nullcontext([*events, message, end])


tool_use = Obj(
    type="agent.custom_tool_use", id="use_1",
    name="lookup_order", input={"order_id": "A104"},
)
waiting = Obj(type="session.status_idle", stop_reason=Obj(type="requires_action"))
source_mock = Mock()
# Each call to stream() gets the next replay in this list.
source_mock.events.stream.side_effect = [
    claude_replay("shipped", tool_use, waiting),
    claude_replay("A104"),
]
check_pair([claude_turn(source_mock, "s2", q) for q in QUESTIONS])

# The first send is the question while the second is the tool result.
result = source_mock.events.send.call_args_list[1].kwargs["events"][0]
assert result["custom_tool_use_id"] == tool_use.id
assert json.loads(result["content"][0]["text"]) == json.loads(sent["output"])
```

### Step 3. Continue the conversation on OpenAI

Set `RUN_OPENAI = True` in the setup cell and rerun the notebook. You can leave `RUN_CLAUDE = False`.

Wait for the first turn to finish and the session to return to `idle` as a message sent prior to that can [steer the current turn](https://developers.openai.com/api/docs/guides/agents-api/sessions) instead of starting a new one.

The follow-up should return `A104` with an empty list of lookups. If the assistant performs another tool call and queries the order again, check that both turns used the same session ID as this should not be needed.

```python
def wait_for_idle(sessions, sid):
    for _ in range(20):
        status = sessions.retrieve(sid).status
        if status == "idle":
            return
        if status != "in_progress":
            raise RuntimeError(f"Session {sid} has status {status}")
        time.sleep(0.5)
    raise TimeoutError(f"Session {sid} has not returned to idle")


if RUN_OPENAI:
    from openai import OpenAI

    with OpenAI(max_retries=0, timeout=60.0) as client:
        sessions = client.beta.agents.sessions
        # Creating the session also sends the first question.
        with start_session(sessions, QUESTIONS[0]) as stream:
            session_id, first = read_turn(sessions, stream)

        # Wait so the follow-up starts a new turn.
        wait_for_idle(sessions, session_id)
        second = openai_turn(sessions, session_id, QUESTIONS[1])
        print(session_id, first, second)
        check_pair([first, second])
```

### Step 4. Handle disconnects in production

If the stream closes early, [retrieve the session](https://developers.openai.com/api/docs/guides/agents-api/sessions/manage) before retrying. Read the saved answer if the turn finished. If the same tool call is still pending, resend its original result.

In production, save tool results before sending them. For example, if a connection drops while you are issuing a refund, check whether the refund went through before trying again.

### Step 5. Move existing conversations

Route new conversations to the OpenAI Agents API and let active sessions on Claude Managed Agents finish. Store the provider and session ID alongside your application’s conversation ID.

If you need to switch midway through a conversation, resolve pending actions first. Start a new session on the OpenAI Agents API with a short summary of the previous conversation. Follow your data retention policy when deciding what to include.

For example, carry over the order ID and look up the latest status, since it may have changed. Pass `question` as the first input to `start_session`.

```python
order_id = "A104"
question = f"We discussed order {order_id} in my last chat. What is its status now?"
```

### Step 6. Choose where files and tools run

What if the customer sends a CSV file instead? In such cases, give the agent an [OpenAI-hosted sandbox](https://developers.openai.com/api/docs/guides/agents-api/environments/openai-hosted) so it can read the file with a shell command. In the example below, we disable outbound network access.

```python
import base64

csv_file = {
    "type": "inline",
    "path": "/workspace/orders.csv",
    "data": base64.b64encode(b"order_id,status\nA104,shipped\n").decode(),
}
hosted = {
    "type": "openai_hosted",
    "network": {"access": "disabled"},
    "files": [csv_file],
}


def read_hosted_csv(client):
    sessions = client.beta.agents.sessions
    with sessions.create(
        # The sandbox reads the CSV, so we can omit lookup_order.
        agent={"model": CONFIG["model"]},
        environment=hosted,
        input="Read /workspace/orders.csv with the shell. Return only A104's status.",
        stream=True,
    ) as stream:
        return read_turn(sessions, stream)
```

To try the CSV example, set `RUN_HOSTED_CSV = True` with `RUN_OPENAI` enabled. This starts a billable sandbox. You can run this cell without repeating the requests in step 3.

```python
RUN_HOSTED_CSV = False

if RUN_OPENAI and RUN_HOSTED_CSV:
    from openai import OpenAI

    with OpenAI(max_retries=0, timeout=60.0) as client:
        print(read_hosted_csv(client))
```

The function should return the session ID and `("shipped", [])`. The empty list means the assistant did not call `lookup_order`.

You can also [prepare a workspace](https://developers.openai.com/api/docs/guides/agents-api/environments/prewarmed) shared across several sessions. Since different sessions can share files and processes, you should keep different customers in isolated workspaces.

To run commands on your own infrastructure, connect a [self-hosted executor](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted). Ensure that you export any [artifacts](https://developers.openai.com/api/docs/guides/agents-api/environments/files) you need before cleanup.

### Step 7. Check integrations and permissions

| Integration | What to check |
| --- | --- |
| MCP servers and vaults | Recreate [Model Context Protocol (MCP) connections](https://developers.openai.com/api/docs/guides/agents-api/tools/mcp) and [credentials](https://developers.openai.com/api/docs/guides/agents-api/tools/vaults). Decide whether OpenAI or your environment connects to each server. Test what happens when access is denied. |
| Tool confirmations | Keep authorization checks in your application. Check which actions support [automatic review](https://developers.openai.com/api/docs/guides/agents-api/sessions/approvals) and which need explicit approval. |
| Skills and memory | Make [skills and plugins](https://developers.openai.com/api/docs/guides/agents-api/tools/plugins) available in the environment. Decide who can access each [memory or history store](https://developers.openai.com/api/docs/guides/agents-api/sessions/memory-and-history). |
| Webhooks and subagents | For a pending action, listen for `agent.session.action_required` in [webhooks](https://developers.openai.com/api/docs/guides/agents-api/sessions/webhooks) and `agent.session.requires_action` in the stream. If you use [subagents](https://developers.openai.com/api/docs/guides/agents-api/multi-agent), check how the main turn ended. |

## Migrating a multi-agent workflow

Let's say the customer now asks, “Can I change the delivery address for A104? When can I return the item?” Suppose one subagent checks the shipping policy and another checks the return policy.

Note that in [Claude Managed Agents](https://platform.claude.com/docs/en/managed-agents/session-threads), a subagent can ask your application to run `lookup_order`. [OpenAI subagents](https://developers.openai.com/api/docs/guides/agents-api/multi-agent) cannot call function tools directly, so we will look up the order once in the application and share only its status.

Leave `RUN_MULTI_AGENT` off to preview the task. To run it live, set it to `True` along with `RUN_CLAUDE` or `RUN_OPENAI`. On Claude, we use [inline subagents](https://platform.claude.com/docs/en/managed-agents/multiagent-orchestration).

```python
RUN_MULTI_AGENT = False
status = lookup_order("lookup_order", {"order_id": "A104"})["status"]
review_task = (
    f"Order status: {status}. Use two subagents, one per policy. "
    "Shipping: address changes are allowed only before shipment. "
    "Returns: items can be returned within 30 days of delivery. "
    "Wait for both reviews. Can I change the address? When can I return the item?"
)

if not RUN_MULTI_AGENT:
    print(review_task)

if RUN_MULTI_AGENT and RUN_CLAUDE:
    from anthropic import Anthropic

    with Anthropic(max_retries=0, timeout=90.0) as source:
        coordinator = source.beta.agents.create(
            name="Policy review",
            model=os.environ["CLAUDE_MODEL"],
            multiagent={
                "type": "multiagent_20261001",
                "workflows": {"type": "disabled"},
            },
        )
        case = source.beta.sessions.create(
            agent=coordinator.id, environment_id=os.environ["CLAUDE_ENVIRONMENT_ID"]
        )
        answer, _ = claude_turn(source.beta.sessions, case.id, review_task)
        print(answer)
```

On OpenAI, we ask for two reviewers in the prompt, and we can limit how many run at once using `max_concurrent_subagents`. The main agent can technically answer both questions on its own, so we check each subagent’s [turn history](https://developers.openai.com/api/docs/guides/agents-api/observability) to confirm both finished, for the purposes of this migration.

```python
if RUN_MULTI_AGENT and RUN_OPENAI:
    from openai import OpenAI

    with OpenAI(max_retries=0, timeout=90.0) as client:
        sessions = client.beta.agents.sessions
        with sessions.create(
            agent={
                "model": CONFIG["model"],
                "multi_agent": {"enabled": True, "max_concurrent_subagents": 2},
            },
            environment={"type": "none"},
            input=review_task,
            stream=True,
        ) as stream:
            # Collect the main agent’s reply.
            review = stream.get_final_result()

        sid = review.session_id
        reviewers = list(sessions.subagents.list(sid))
        assert len(reviewers) == 2, "Expected two reviewers"
        for reviewer in reviewers:
            turns = sessions.subagents.turns.list(reviewer.id, session_id=sid, limit=1)
            assert turns.data and turns.data[0].status == "completed"
        print(review.output_text)
```

For our example here, since `A104` has shipped already, the customer can no longer change the address. Also per policy, the 30-day return window starts on delivery.

## Final validation checklist

| Check | What a passing run looks like |
| --- | --- |
| Tool use | The first question triggers one lookup for `A104` and the answer is `shipped`. |
| Conversation state | The second question uses the same session and returns `A104` without a lookup. |
| Authorization | An unknown or unauthorized order reveals no customer data. Sensitive changes require approval. |
| Duplicate notifications | Two notifications for the same call ID produce one tool result within the turn. |
| Turn outcome | The application distinguishes a completed turn from a failure, cancellation, or dropped connection. |
| Isolation | Each customer can access only the intended files and network destinations. |

## Recommended test order

1. Leave both live flags off. Check that each result matches the original call and that both handlers return the same order data. A duplicate notification should produce only one result.
2. Run the same questions with the same data and permissions on both platforms. If you already have a Claude baseline, feel free to use that.
3. Try an unknown order and one that belongs to another customer. Drop the connection during a tool call and cancel a turn. Investigate any unauthorized access or repeated action.
4. Compare answer quality and tool arguments. Measure latency and cost per successful task. Include requests that have failed in production.
5. Start with migrating a small traffic of new conversations before a broader rollout.

## Conclusion

The OpenAI Agents API and Claude Managed Agents accept the same JSON Schema for `lookup_order`. We kept the access checks in the function. Most of the migration involved changing *how* the application starts a session and handles tool calls.

- **Keep business rules in your application:** The agent supplies an order ID. Your application decides whether the signed-in customer can access it.
- **Choose the environment for the task:** The database lookup needs no sandbox. The CSV example needs a shell and access to the file.
- **Match each result to its request:** The OpenAI Agents API uses `turn_id` and `call_id`. Claude Managed Agents uses `custom_tool_use_id`. After sending the result, keep listening until the turn completes, fails, or is cancelled.
