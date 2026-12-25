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

The limit is inclusive. A $642 limit allows AS-301. A $600 limit requires escalation. These are expected outcomes for the migration test. You only need the OpenAI side of the migration to run these checks.

### Run the policy locally

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). Start in the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook) and run the remaining commands in the example directory.

```bash
cd examples/agents_sdk/migrate-from-claude-agent-sdk
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python flight_migration.py
```

The default mode checks the fixture against the local policy and prints the two expected decisions.

```text
$700: AS-301
$600: escalate
```

## Port the tools and the agent loop

Move the business rules first. The [migrated example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/migrate-from-claude-agent-sdk/flight_migration.py) keeps the route, date and budget in the host application. It exposes two functions without arguments. The model can request fares or a policy check. It cannot pass a higher budget to the policy function.

| In the original flight app | In the [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/quickstart) | What to verify |
| --- | --- | --- |
| `ClaudeAgentOptions(system_prompt=...)` | `Agent(instructions=...)` | The agent recommends a flight or escalates. |
| `@tool` functions on the travel MCP server | `@function_tool` functions in `Agent.tools` | Only the two read-only tools are available to the advisor. |
| `allowed_tools` pre-approves matching calls in the original setup | Choose which tools to expose, then set `needs_approval` for operations that need a decision | A tool being visible does not authorize a change. |
| `ClaudeSDKClient.query` and `receive_response` | `await Runner.run(...)` and `result.final_output` | Check the actions the agent took and validate the typed result. |

The agent calls `search_flights` once, then `check_travel_policy` once. The policy tool evaluates all fares against the original limit and refund rule. The agent returns a flight ID or `null`. The application checks the order of the tool calls and compares the ID with the expected decision. Even a correct guess fails if the model skipped the policy check.

For your own app, capture representative decisions before changing SDKs. Include cases where the agent should decline or ask for more information. Replace the two fixed expectations with those cases in your evaluation suite. Keep authorization and fare validation in the application.

### Run the migrated advisor

Set `OPENAI_API_KEY` in your shell. The following command makes paid requests to `gpt-6-luna`. The example sends its instructions, tool definitions, fictional requests and synthetic results to OpenAI. The sample disables SDK tracing and sets `store=False` for the model.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python flight_migration.py --live
```

Expect the same two lines as the local run. Each case allows three model turns for search, policy lookup and a final decision. If the run fails, check your model access, then run the offline tests below. The script exits with an error on a different decision or tool sequence.

## Add approvals for side effects with human review

Imagine a traveler already has a booking and wants a checked bag. Recommending a flight never creates that booking. The following command starts a fresh, independent booking in memory. It also uses the paid OpenAI API.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python flight_migration.py --live --bag
```

1. The baggage agent can call only `add_checked_bag`. Its `needs_approval=True` setting pauses the run before the counter changes.
2. The host requires exactly one pending call for booking `AS-301` and one bag. It rejects unexpected requests before prompting you.
3. Press Enter at the prompt to reject the request. Expect `AS-301 bags in memory: 0`.
4. Run the command again and type `y` to approve the example. Expect `AS-301 bags in memory: 1`. The counter disappears when the process exits.

The program gets the paused run with `first.to_state()`. It calls `state.approve(call)` or `state.reject(call)` on that one request and passes the state back to `Runner.run`. This resumes the same run. The program checks the actual counter after the decision. It stops if another approval appears.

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
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_flight_migration.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

Repeat the live advisor and both baggage decisions after a model, prompt, SDK or policy change. The [historical walkthrough](https://github.com/openai/openai-cookbook/blob/5c77c7f651af51a26ed07eb867a2a7f0e3490140/examples/agents_sdk/migrate-from-claude-agent-sdk/README.md) preserves the original source-side code and additional examples of hooks, handoffs and guardrails.
