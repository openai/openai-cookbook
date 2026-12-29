# Migrate from the Claude Agent SDK to the OpenAI Agents SDK

A travel assistant recommends a refundable $642 flight. After a migration, it recommends the same flight. How do you know it still checked the travel policy?

The [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/migrate-from-claude-agent-sdk/flight_migration.py) verifies both tool calls and the final decision. Then it exercises a separate task that needs your approval. You can run the policy checks without a key and test the migrated agent with the OpenAI API. No real tickets, airline accounts or payment systems are involved.

## Define what must stay the same

The [original Claude Agent SDK example](https://github.com/openai/openai-cookbook/blob/5c77c7f651af51a26ed07eb867a2a7f0e3490140/examples/agents_sdk/migrate-from-claude-agent-sdk/README.md#baseline-claude-agent-sdk-implementation) registers two read-only tools on an in-process MCP server. It searches fares and checks travel policy. Start with a small set of decisions you can verify independently of either model.

Use the original fictional fares from SFO to JFK on May 10, 2026. The date is fixed so the test never depends on live inventory.

| Flight | Price | Refundable | Decision with a $700 limit |
| --- | ---: | --- | --- |
| AS-301 | $642 | Yes | Recommend |
| UA-882 | $735 | Yes | Over budget |
| DL-441 | $689 | No | Exclude |

You can try the policy in Python without either SDK. The application supplies the user's original budget and checks every fare, including the nonrefundable one. Try a limit exactly equal to the price of AS-301, too.

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class Flight:
    flight_id: str
    price_usd: int
    refundable: bool


# The original migration guide's fixed route and date, not live fares.
FLIGHTS = (
    Flight("AS-301", 642, True),
    Flight("UA-882", 735, True),
    Flight("DL-441", 689, False),
)


def eligible(limit: int) -> list[str]:
    return [f.flight_id for f in FLIGHTS if f.refundable and f.price_usd <= limit]


for budget in (700, 642, 600):
    print(budget, eligible(budget))
```

```text
700 ['AS-301']
642 ['AS-301']
600 []
```

The limit is inclusive. At $642, AS-301 still qualifies. At $600, the empty list tells the advisor to escalate.

### Run the policy locally

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). Start in the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook) and run the remaining commands in the example directory.

```bash
cd examples/agents_sdk/migrate-from-claude-agent-sdk
uv run --no-env-file --python 3.14 --locked python flight_migration.py
```

The default mode checks the fixture against the local policy and prints the two expected decisions.

```text
$700: AS-301
$600: escalate
```

### Claude custom tools

In the original app, each tool was a function decorated with `@tool`. The Claude Agent SDK exposed the two functions through an in-process MCP server.

```python
travel_tools = create_sdk_mcp_server(
    name="travel",
    version="1.0.0",
    tools=[search_flights, check_travel_policy],
)

options = ClaudeAgentOptions(
    system_prompt=(
        "You help users evaluate flight options. "
        "Always search flights and check travel policy before recommending. "
        "Recommend a compliant option when one exists. "
        "If no compliant option exists, recommend escalation instead. "
        "Do not purchase tickets or charge a card."
    ),
    mcp_servers={"travel": travel_tools},
    # Pre-approve these travel MCP tools so the demo runs without
    # permission prompts. This does not hide or disable other tools.
    # Use `tools` and/or `disallowed_tools` for hard availability limits.
    allowed_tools=[
        "mcp__travel__search_flights",
        "mcp__travel__check_travel_policy",
    ],
)
```

The app passed this server to `ClaudeAgentOptions` under the name `travel`. Its `allowed_tools` list pre-approved the two read-only calls. Keep that permission decision separate from the decision about which tools to register.

## Port the tools and the agent loop

Move the business rules first. The [migrated example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/migrate-from-claude-agent-sdk/flight_migration.py) keeps the route, date and budget in the host application. It exposes two functions without arguments. The model can request fares or a policy check. It cannot pass a higher budget to the policy function.

| In the original flight app | In the [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/quickstart) | What to verify |
| --- | --- | --- |
| `ClaudeAgentOptions(system_prompt=...)` | `Agent(instructions=...)` | The agent recommends a flight or escalates. |
| `@tool` functions on the travel MCP server | `@function_tool` functions in `Agent.tools` | Only the two read-only tools are available to the advisor. |
| `allowed_tools` pre-approves matching calls in the original setup | Choose which tools to expose, then set `needs_approval` for operations that need a decision | A tool being visible does not authorize a change. |
| `ClaudeSDKClient.query` and `receive_response` | `await Runner.run(...)` and `result.final_output` | Check the actions the agent took and validate the typed result. |

### Port the custom tools

In `flight_migration.py`, the policy tool inside `recommend` uses the caller's `limit`. Both functions record their calls in order. The search returns all three fares so you can see why a cheap flight might still fail the policy check.

```python
calls = []


@function_tool
def search_flights() -> list[dict]:
    """List the fixed route's fares, including non-refundable flights."""
    calls.append("search")
    return [asdict(f) for f in FLIGHTS]


@function_tool
def check_travel_policy() -> list[str]:
    """Return IDs of refundable flights within the user's original budget."""
    calls.append("policy")
    return eligible(limit)
```

### Port the run loop

Pass the functions directly to `Agent`. The following excerpt uses the configured OpenAI model and the sample's `Recommendation` output type. Run these SDK calls through the paid command below.

```python
agent = Agent(
    name="Travel advisor",
    model=model,
    model_settings=settings(),
    instructions=(
        "Call search_flights, then check_travel_policy, each exactly once. "
        "Choose the cheapest allowed flight. If none qualifies return a null "
        "flight_id to escalate. Never book or charge anything."
    ),
    tools=[search_flights, check_travel_policy],
    output_type=Recommendation,
)
result = await Runner.run(
    agent,
    f"Recommend a refundable flight from {ROUTE} for at most ${limit}.",
    max_turns=3,
    run_config=RunConfig(tracing_disabled=True),
)
if calls != ["search", "policy"]:
    raise ValueError("Expected a search followed by a policy check.")
answer = result.final_output.flight_id
if answer != CASES[limit]:
    raise ValueError("The recommendation differs from the migration fixture.")
```

Check both the tool sequence and the flight ID. Even a correct guess fails if the model skipped the policy check.

For your own app, capture representative decisions before changing SDKs. Include cases where the agent should decline or ask for more information. Replace the two fixed expectations with those cases in your evaluation suite. Keep authorization and fare validation in the application.

### Run the migrated advisor

Set `OPENAI_API_KEY` in your shell. The following command makes paid requests to `gpt-6-luna`. The example sends its instructions, tool definitions, fictional requests and synthetic results to OpenAI. The sample disables SDK tracing and sets `store=False` for the model.

```bash
uv run --no-env-file --python 3.14 --locked python flight_migration.py --live
```

Expect the same two lines as the local run. Each case allows three model turns for search, policy lookup and a final decision. If the run fails, check your model access, then run the offline tests below. The script exits with an error on a different decision or tool sequence.

## Add approvals for side effects with human review

Imagine a traveler already has a booking and wants a checked bag. Recommending a flight never creates that booking. The following command starts a fresh, independent booking in memory. It also uses the paid OpenAI API.

```bash
uv run --no-env-file --python 3.14 --locked python flight_migration.py --live --bag
```

1. The baggage agent can call only `add_checked_bag`. Its `needs_approval=True` setting pauses the run before the counter changes.
2. The host requires exactly one pending call for booking `AS-301` and one bag. It rejects unexpected requests before prompting you.
3. Press Enter at the prompt to reject the request. Expect `AS-301 bags in memory: 0`.
4. Run the command again and type `y` to approve the example. Expect `AS-301 bags in memory: 1`. The counter disappears when the process exits.

In `baggage`, the write itself checks the booking and quantity even after approval.

```python
@function_tool(needs_approval=True, failure_error_function=None)
def add_checked_bag(booking_id: str, bags: int) -> str:
    """Add one checked bag to the existing sample booking."""
    if booking_id != "AS-301" or bags != 1 or booking.bags:
        raise ValueError("Invalid or duplicate request.")
    booking.bags += bags
    return "added"
```

After the first `Runner.run` returns, check that the tool paused before it made a change. `review_request` validates the pending call and asks for a decision. Resume with the saved state so the SDK applies that decision to the same call.

```python
if len(first.interruptions) != 1 or booking.bags:
    raise ValueError("Expected one paused request before any change.")
call = first.interruptions[0]
state = first.to_state()
approved = review_request(call)
if approved:
    state.approve(call)
else:
    state.reject(call)
resumed = await Runner.run(agent, state, run_config=config)
if resumed.interruptions or booking.bags != int(approved):
    raise ValueError("Unexpected result after review.")
```

In a real application, authenticate the reviewer, verify access to the booking, show any fee, and bind the decision to the exact proposed change. Protect the write against retries. A prompt in a terminal only demonstrates [the interruption and resume flow](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals).

## Map the rest of the application

### Sandbox as a tool

Some deployments run the agent and tools in the same environment. If your application does this, inventory the credentials, files, network access and tools available to the agent before moving it.

![One Claude Agent SDK deployment with the agent and tools in a sandbox behind a gateway](assets/claude-agent-sdk-pattern.png)

For a workflow that needs to execute code, the host can keep credentials and approvals in its trusted runtime and give the agent [a sandbox for workspace tasks](https://developers.openai.com/api/docs/guides/agents/sandboxes). Limit which files and tools cross that boundary. The flight example needs only local functions.

![An OpenAI Agents SDK deployment where the host controls the agent loop and delegates workspace operations to a sandbox](assets/openai-agents-sdk-pattern.png)

### Skills, hooks and state

| Source feature | Decide where that behavior belongs |
| --- | --- |
| `CLAUDE.md` or skills | Move product behavior to `Agent.instructions`. Put project conventions in `AGENTS.md` for tools that read it. Explicitly configure any skill discovery and execution your runtime needs. |
| Hooks and permission callbacks | Use `RunHooks` or `AgentHooks` to observe events. Enforce policy in the application, tool guardrails or approval flow. Use blocking input checks when a tool must never run before validation. |
| Subagents | Expose a specialist with `as_tool` when the manager owns the answer. Use a [handoff](https://developers.openai.com/api/docs/guides/agents/orchestration) when the specialist should take over. |
| Session history | Choose one [conversation history strategy](https://developers.openai.com/api/docs/guides/agents/running-agents) for later turns. Keep interrupted run state separate so an approval continues the original action. |

## Test the migration

The [tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/migrate-from-claude-agent-sdk/test_flight_migration.py) use the SDK runner and scripted model responses. They exercise tool selection and ordering, budget boundaries, escalation, approval and rejection, missing input, and malformed or repeated requests without an API key.

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_flight_migration.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

Repeat the live advisor and both baggage decisions after a model, prompt, SDK or policy change. The [historical walkthrough](https://github.com/openai/openai-cookbook/blob/5c77c7f651af51a26ed07eb867a2a7f0e3490140/examples/agents_sdk/migrate-from-claude-agent-sdk/README.md) preserves the original source-side code and additional examples of hooks, handoffs and guardrails.
