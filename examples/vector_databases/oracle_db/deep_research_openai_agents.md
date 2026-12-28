# Enabling long-term agent memory with Oracle AI Agent Memory

A research agent can start a fresh conversation and still recall a finding from earlier work. How can you tell whether it retrieved a saved note or just replayed the conversation?

This example implements the OpenAI Agents SDK `Session` protocol with Oracle AI Agent Memory. It stores two kinds of records in Oracle AI Database.

| Record | Who writes it | How the agent gets it back |
| --- | --- | --- |
| `message` | The SDK passes conversation items to `add_items`. | `get_items` replays items in order for one session, user and agent. |
| `memory` | The agent calls `save_research_finding` with a topic and a short finding. | `recall_research_findings` searches across sessions for the same user and agent. |

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/vector_databases/oracle_db/research_memory.py).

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

Export `OPENAI_API_KEY`, `TAVILY_API_KEY`, `DB_USER`, `DB_PASSWORD` and `DB_CONNECT_STRING` from a secret manager. Set `OPENAI_MODEL` to override the default, `gpt-5.4`. The example uses public genomics questions for education. Keep patient information out of the prompts. The answers are research notes and shouldn’t be used for medical advice.

Run the live command from the same directory.

```bash
uv run --python 3.12 --locked --group research research_memory.py --live
```

## 3. Configure storage and scope

In `research`, `OracleAgentMemory` uses `text-embedding-3-small` for semantic search and `SchemaPolicy.CREATE_IF_NECESSARY` to create missing objects with the `genome_` prefix. Automatic memory extraction is disabled. Only an explicit tool call saves a durable finding.

The script registers a user and an agent with the same run ID. Keep the printed `Run scope` value for cleanup.

```python
from uuid import uuid4

RUN_ID = uuid4().hex

USER_ID = f"genome-researcher-{RUN_ID}"
AGENT_ID = f"deep-research-agent-{RUN_ID}"
```

Each execution creates a new pair of IDs. To test cross-session recall, use the two sessions in one execution. Restarting the script changes the search scope even though the earlier records remain in Oracle.

## 4. Replay the current conversation

For each research question, `Runner.run(research_agent, q, session=session)` loads earlier items and appends the new turn. The adapter implements `get_items`, `add_items`, `pop_item` and `clear_session`. Its message query filters by thread, user, agent and the `session_item` marker.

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

## 5. Save and recall findings

The agent instructions ask it to recall prior work first, call `tavily_search` when it needs additional sources and cite the sources in its answer. The `save_research_finding` tool writes one concise finding at a time. Here are the write and read operations inside the two memory tools.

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

## 6. Verify continuity in a fresh session

After the first three questions, the script prints a `Memory inspection` table. Check the saved notes for concise findings and compare them with the cited sources. The count comes from a search limited to ten matches. The script flags notes starting with `{`, so manually check for other raw tool output too.

The follow-up uses a new thread. This excerpt shows where to check for an empty transcript just before calling the runner.

```python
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

## 7. Clean up

The connection closes even when a query fails. Closing it leaves the messages and findings in Oracle. Use the printed run ID to identify test data for removal under your database retention policy. Avoid dropping shared tables.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/vector_databases/oracle_db/deep_research_openai_agents.ipynb).
