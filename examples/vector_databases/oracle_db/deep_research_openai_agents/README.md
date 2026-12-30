# Enabling Long-Term Agent Memory with Oracle AI Agent Memory



**Framework:** OpenAI Agents SDK | **Web search:** Tavily | **Memory:** Oracle AI Agent Memory on Oracle AI Database

Long-running agent workflows often need more than short-term conversation replay. They need a way to remember durable findings, decisions, and reusable context across sessions, so the agent can continue from prior work instead of starting from scratch each time.

This example demonstrates an **Oracle-backed Session pattern for the OpenAI Agents SDK**. It is not a general-purpose OpenAI memory implementation. The Agents SDK `Session` interface stores short-term conversation history for the current agent loop; durable research findings are saved separately through explicit memory tools backed by Oracle AI Agent Memory.

The example uses a **deep research agent** for human genome exploration, but the core pattern is broader: combine OpenAI Agents SDK session persistence with a durable memory layer for reusable findings. The agent uses Tavily for live web research, stores OpenAI Agents SDK session items in Oracle AI Database, and saves durable findings through a dedicated `save_research_finding` tool.

## Why Long-Term Memory Matters

Short-term session memory helps an agent keep the current conversation coherent. Long-term memory solves a different problem: it lets an agent preserve selected findings across sessions, resume prior work, and avoid rediscovering facts that were already researched.

For this example, session items and durable findings have different lifecycles. Session items are raw conversation state used for replay inside the agent loop. Durable findings are curated, searchable conclusions that the agent deliberately saves through a tool.

Oracle AI Agent Memory fits this pattern when an application already operates on Oracle AI Database and needs governed durable memories, semantic search over saved findings, and scoped access to both short-term session replay and long-term memory on one database-backed substrate.

---

## Operational Modes in Agent Applications

AI agent applications generally fall into three operational modes:

| Mode | Shape | Typical use |
|---|---|---|
| **Assistant** | Turn-by-turn conversational | Customer support, coding copilot, chat UIs |
| **Deep Research** | Multi-step autonomous investigation | Literature review, market research, technical scoping |
| **Workflow** | Predetermined sequence of steps, often with conditional branches | Approval pipelines, compliance checks, structured triage |

> **Note:** This example focuses on the Deep Research mode.
>
> A deep-research agent plans, retrieves, synthesises, and accumulates findings over long-horizon investigations. Memory is central, but not all memory has the same lifecycle: session items support short-term continuity, while durable findings are curated facts the agent can reuse across sessions.

## What You'll Learn

- How to implement the **OpenAI Agents SDK `Session` protocol** against a custom backend (Oracle AI Agent Memory)
- How to wrap **Tavily** as a `function_tool` the agent can call
- How to store long-lived research findings as durable **memories** (separate from short-term conversation history)
- How to verify memory continuity across sessions — the agent can pick up where it left off

> **💡 Key insight:** Short-term memory (conversation history for the current run) and long-term memory (durable findings across sessions in the same run) are different access patterns over the same store. We use `Session` for the former and `add_memory()` for the latter.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, switch to the [Oracle Database directory](https://github.com/openai/openai-cookbook/tree/main/examples/vector_databases/oracle_db) and run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/vector_databases/oracle_db/research_memory.py).

```bash
cd examples/vector_databases/oracle_db
python3 research_memory.py
```

The offline check needs only the standard library. It uses an in-memory store that returns rows in reverse order. The adapter sorts them by `session_seq` before replay. Try the same check from the example directory.

```python
import asyncio
from types import SimpleNamespace

from research_memory import LocalStore, OracleAgentMemorySession


async def replay():
    client = SimpleNamespace(_store=LocalStore(), create_thread=lambda **kwargs: None)
    first = OracleAgentMemorySession("one", client, "user", "agent")
    fresh = OracleAgentMemorySession("two", client, "user", "agent")
    turns = [
        {"role": "user", "content": "Find public BRCA1 sources."},
        {"role": "assistant", "content": "Start with NCBI."},
    ]
    await first.add_items(turns)
    if await first.get_items() != turns or await fresh.get_items():
        raise RuntimeError("Session order or isolation failed")
    print("Replayed two messages in order. Fresh session has zero messages.")


asyncio.run(replay())
```

```text
Replayed two messages in order. Fresh session has zero messages.
```

Both sessions use the same client, user and agent. Only the session ID changes. This checks replay order and isolation. The next steps use a real database to test whether a saved finding is available to the second session.

## 1. Prepare the live environment

The live path needs an Oracle AI Database configured for vector search and a dedicated schema with privileges to create tables. Use public research questions only. Model, embedding, database and web search calls can incur charges. The script creates persistent records in the selected schema.

## 2. Configure API keys and the Oracle connection

Export `OPENAI_API_KEY`, `TAVILY_API_KEY`, `DB_USER`, `DB_PASSWORD` and `DB_CONNECT_STRING` from a secret manager. Set `OPENAI_MODEL` to override the default model, `gpt-5.4`. Run the command from the same directory.

```bash
uv run --python 3.12 --locked --group research research_memory.py --live
```

## 3. Connect to Oracle AI Database and initialise the memory client

`OracleAgentMemory` is the governed memory client. In this example, automatic extraction is disabled so the separation is explicit:

- **Session items** are short-term OpenAI Agents SDK conversation state used for replay.
- **Research findings** are durable memories written only through the `save_research_finding` tool.

We use `text-embedding-3-small` for semantic search over durable findings.

> **💡 Key insight:** `schema_policy` controls how the library interacts with the DB on startup. `REQUIRE_EXISTING` never issues DDL. `CREATE_IF_NECESSARY` fills in missing objects and is safer for demos and development. `RECREATE` drops and rebuilds objects and should not be the default in a shared schema.

## 4. Register the research user and agent

The script registers a user and an agent with the same run ID. Keep the printed `Run scope` value for cleanup.

```python
from uuid import uuid4

RUN_ID = uuid4().hex

USER_ID = f"genome-researcher-{RUN_ID}"
AGENT_ID = f"deep-research-agent-{RUN_ID}"
```

Each execution creates a new pair of IDs. To test cross-session recall, use the two sessions in one execution. Restarting the script changes the search scope even though the earlier records remain in Oracle.

## 5. Implement the `Session` protocol on top of Oracle AI Agent Memory

The OpenAI Agents SDK `Session` protocol handles **short-term session persistence**: the runner asks for previous items and appends new items during the agent loop.

In this implementation, session items are stored as Oracle Agent Memory `message` records with `metadata={"session_item": true}`. They are scoped by `session_id`, `user_id`, and `agent_id`, and they are used only for replaying the conversation. Durable long-term findings are stored separately as `memory` records through the `save_research_finding` tool.

The adapter stores a sequence number with each item. This method selects the records to sort and replay.

```python
def _session_records(self) -> list:
    return self._store.list(
        "message",
        thread_id=self.session_id,
        user_id=self._user_id,
        agent_id=self._agent_id,
        limit=10_000,
        metadata_filter={"session_item": True},
    )
```

The adapter uses the client’s private `_store` interface and reads up to 10,000 records. Check compatibility and pagination before adapting it to longer histories.

> **Important:** Raw model/tool messages can be large and noisy. They should not appear as long-term research findings unless a tool deliberately promotes a concise conclusion.

## 6. Define the agent's tools

The agent needs three tools:

1. **`tavily_search`** — live web search for up-to-date genomics sources
2. **`save_research_finding`** — persist a durable research note the agent can recall in future sessions
3. **`recall_research_findings`** — search the long-term memory for prior findings on a topic

Tools 2 and 3 are how the agent manages its **long-term** memory. They're distinct from the `Session` machinery, which handles short-term conversation history automatically.

In `save_research_finding`, the agent supplies a topic and a finding. The application supplies the user and agent IDs.

```python
memory_id = memory_client.add_memory(
    f"[{topic}] {finding}",
    user_id=USER_ID,
    agent_id=AGENT_ID,
    metadata={"topic": topic, "kind": "research_finding", "durable": True},
)
```

The search requires exact user and agent matches and limits results to `memory` records. Leaving out the thread ID lets the agent retrieve notes from other sessions in the same scope.

```python
results = memory_client.search(
    query,
    user_id=USER_ID,
    agent_id=AGENT_ID,
    exact_user_match=True,
    exact_agent_match=True,
    max_results=max_results,
    record_types=["memory"],
)
```

An empty search returns `(no prior durable findings)`. If the tool never saves a note, replaying the conversation won’t add one to the search results.

> **📌 The `@function_tool` decorator** auto-generates the tool's JSON schema from Python type hints and parses the docstring for the description the LLM sees. Write informative docstrings — the LLM reads them.

## 7. Construct the research agent

The agent's `instructions` are its system prompt — the place to encode the behaviour you want. For a deep-research agent, the instructions should emphasise:

1. **Recall before research** — check long-term memory before hitting the web
2. **Cite sources** — so findings are traceable
3. **Save what's worth remembering** — commit durable conclusions explicitly

> **💡 Key insight:** A deep-research agent's output quality is largely determined by how well its instructions distinguish *research* (retrieve + synthesise) from *conversation* (respond + acknowledge). Encode that distinction in the system prompt.

## 8. Run a research session

We create a session (tied to a `thread_id` in the memory store) and run the agent over a sequence of research questions. Because we pass `session=session` to `Runner.run`, the SDK will automatically inject prior conversation items at the start of each turn and persist new items at the end.

> **📌 Separation of concerns.**
> - The `Session` persists the **raw conversation** (working memory).
> - The agent's `save_research_finding` tool persists **durable findings** (long-term memory).
> Both live in the same Oracle database but are accessed through different interfaces.

Because this example uses live web search and model generation, exact wording, citations, and ranking may vary between runs. The important behavior to verify is that the agent recalls durable findings before researching, cites sources, and saves new findings explicitly through the memory tool.

## 9. Inspect what the agent remembered

At this point the agent has accumulated two different kinds of records:

- **Short-term session items**: raw OpenAI Agents SDK items that replay the conversation for the current session.
- **Durable research findings**: concise conclusions the agent deliberately saved through `save_research_finding`.

The two lists should look different. Session items may include user messages, tool calls, and tool outputs. Durable findings should be short, factual, reusable research notes — not raw `call_id` JSON or full tool output.

After the first three questions, the script prints a `Memory inspection` table. Check the saved notes for concise findings and compare them with the cited sources. The count comes from a search limited to ten matches. The script flags notes starting with `{`, so manually check for other raw tool output too.

## 10. Verify continuity — resume a fresh session with the same memory store

To test the follow-up in `research`, check the transcript just before the first call on the new thread. Running this check uses the same paid services as the live example.

```python
from agents import Runner


async def check_fresh_session(memory_client, research_agent, followup):
    fresh_session = OracleAgentMemorySession(
        session_id=f"genome-session-{RUN_ID}-002",
        client=memory_client,
        user_id=USER_ID,
        agent_id=AGENT_ID,
    )
    assert await fresh_session.get_items() == []
    return await Runner.run(research_agent, followup, session=fresh_session)
```

To confirm recall, inspect the returned run’s `new_items`. Look for a `recall_research_findings` call and a matching tool output containing a note from the table. The follow-up answer alone could also come from a new search or the model’s own knowledge.

This is an educational genomics example, not medical advice. The follow-up asks the agent to summarize guideline-backed discussion topics with citations, not to provide patient-specific clinical recommendations.

## 11. Clean up

The connection closes even when a query fails. Closing it leaves the messages and findings in Oracle. Use the printed run ID to identify test data for removal under your database retention policy. Avoid dropping shared tables.

## Key Takeaways

> **🎯 1. The `Session` protocol is the clean integration point.** This backend provides a `session_id` and four async methods (`get_items`, `add_items`, `pop_item`, `clear_session`). You don't have to modify the runner — you implement the protocol and pass an instance via `session=`.

> **🎯 2. Session persistence is not the same as long-term memory.** The session handles short-term conversation replay for the current agent loop. Durable findings should be concise conclusions written through explicit tools, not raw conversation or tool output dumped into long-term memory.

> **🎯 3. Instructions steer memory usage.** A deep-research agent must be explicitly told to *recall before researching* and *save durable conclusions*. Otherwise the LLM will treat memory as optional decoration and the store will fill up with low-value content.

> **🎯 4. Use safe schema defaults.** `CREATE_IF_NECESSARY` is safer for demos and development than a destructive recreate policy. Reserve destructive schema reset paths for isolated demo schemas.

> **🎯 5. Oracle AI Database gives you one governed substrate for both tiers.** Short-term session items and durable findings can live in one backend while remaining separate record types with different lifecycles.

> **🎯 6. Continuity is testable.** A new `session_id` with the same `user_id` / `agent_id` lets the agent search for prior durable findings. Check the actual tool output to confirm recall. That's the simplest end-to-end test of a memory-aware agent.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/vector_databases/oracle_db/deep_research_openai_agents.ipynb).
