"""Keep ordered session messages separate from durable Oracle research findings."""

import argparse
import asyncio
import json
import os
from types import SimpleNamespace
from uuid import uuid4


class OracleAgentMemorySession:
    """Session backend that persists OpenAI Agents SDK items in Oracle AI Database.

    Session items are short-term replay state stored as message records. Durable
    research findings are saved separately via the save_research_finding tool.
    """

    def __init__(self, session_id: str, client, user_id: str, agent_id: str):
        self.session_id = session_id
        self._client = client
        self._store = client._store
        self._user_id = user_id
        self._agent_id = agent_id
        try:
            self._client.create_thread(
                thread_id=session_id,
                user_id=user_id,
                agent_id=agent_id,
                extract_memories=False,
            )
        except ValueError:
            pass  # thread already exists
        self._next_session_seq = self._load_next_session_seq()

    async def get_items(self, limit: int | None = None) -> list:
        records = self._session_records()
        ordered = sorted(records, key=self._session_sort_key)
        if limit is not None:
            if limit < 0:
                raise ValueError("Negative item limit")
            ordered = ordered[-limit:] if limit else []
        return [json.loads(r.content) for r in ordered]

    async def add_items(self, items: list) -> None:
        if not items:
            return
        start_seq = self._next_session_seq
        metadata = [
            {
                "session_item": True,
                "session_id": self.session_id,
                "session_seq": start_seq + offset,
            }
            for offset, _ in enumerate(items)
        ]
        self._store.add(
            contents=[json.dumps(item) for item in items],
            record_type="message",
            thread_ids=self.session_id,
            user_ids=self._user_id,
            agent_ids=self._agent_id,
            roles=[self._message_role(item) for item in items],
            metadata=metadata,
        )
        self._next_session_seq = start_seq + len(items)

    async def pop_item(self) -> dict | None:
        records = self._session_records()
        if not records:
            return None
        last = max(records, key=self._session_sort_key)
        self._store.delete("message", last.id)
        return json.loads(last.content)

    async def clear_session(self) -> None:
        records = self._session_records()
        for r in records:
            self._store.delete("message", r.id)
        self._next_session_seq = 0

    def _session_records(self) -> list:
        return self._store.list(
            "message",
            thread_id=self.session_id,
            user_id=self._user_id,
            agent_id=self._agent_id,
            limit=10_000,
            metadata_filter={"session_item": True},
        )

    def _load_next_session_seq(self) -> int:
        seqs = [self._session_seq(r) for r in self._session_records()]
        seqs = [seq for seq in seqs if seq is not None]
        return max(seqs) + 1 if seqs else 0

    @staticmethod
    def _record_metadata(record) -> dict:
        metadata = getattr(record, "metadata", None) or {}
        if isinstance(metadata, str):
            try:
                return json.loads(metadata)
            except json.JSONDecodeError:
                return {}
        return metadata if isinstance(metadata, dict) else {}

    @classmethod
    def _session_seq(cls, record) -> int | None:
        seq = cls._record_metadata(record).get("session_seq")
        try:
            return int(seq)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _session_sort_key(cls, record) -> tuple:
        seq = cls._session_seq(record)
        if seq is not None:
            return (1, seq)
        # Fallback only covers records created before this example stored session_seq.
        created_at = getattr(record, "created_at", "") or ""
        return (0, str(created_at), str(getattr(record, "id", "")))

    @staticmethod
    def _message_role(item: dict) -> str:
        role = item.get("role") if isinstance(item, dict) else None
        if role in {"user", "assistant", "system", "tool"}:
            return role
        return "user"


class LocalStore:
    """Implement just the message operations the adapter needs for an offline replay."""

    def __init__(self):
        self.rows = {}

    def add(self, *, contents, thread_ids, user_ids, agent_ids, metadata, **kwargs):
        for content, meta in zip(contents, metadata, strict=True):
            key = uuid4().hex
            self.rows[key] = SimpleNamespace(
                id=key,
                content=content,
                metadata=meta,
                scope=(thread_ids, user_ids, agent_ids),
            )

    def list(self, kind, *, thread_id, user_id, agent_id, **kwargs):
        return [
            r
            for r in reversed(self.rows.values())
            if r.scope == (thread_id, user_id, agent_id)
        ]

    def delete(self, kind, key):
        del self.rows[key]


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


async def research(connection, MODEL):
    from oracleagentmemory.core import OracleAgentMemory
    from oracleagentmemory.core.dbschemapolicy import SchemaPolicy

    memory_client = OracleAgentMemory(
        connection=connection,
        embedder="text-embedding-3-small",  # OpenAI-compatible; 1536 dims
        extract_memories=False,  # durable findings are saved explicitly via tool calls
        schema_policy=SchemaPolicy.CREATE_IF_NECESSARY,
        table_name_prefix="genome_",  # isolates this example's tables from others
    )
    print(
        "Memory client ready with safe schema policy:",
        SchemaPolicy.CREATE_IF_NECESSARY.value,
    )

    RUN_ID = uuid4().hex

    USER_ID = f"genome-researcher-{RUN_ID}"
    AGENT_ID = f"deep-research-agent-{RUN_ID}"

    for create_fn, eid, info in [
        (
            memory_client.add_user,
            USER_ID,
            "Genomics researcher exploring human disease associations.",
        ),
        (
            memory_client.add_agent,
            AGENT_ID,
            "Deep-research agent with web search and long-term memory.",
        ),
    ]:
        try:
            create_fn(eid, info)
            print(f"Registered: {eid}")
        except ValueError:
            print(f"Already exists: {eid}")

    print(f"Run scope: {RUN_ID}")

    from agents import function_tool
    from tavily import TavilyClient

    _tavily = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])

    @function_tool
    def tavily_search(query: str, max_results: int = 5) -> str:
        """Search the live web for recent, authoritative genomics sources.

        Use this to pull current information from NCBI, OMIM, peer-reviewed journals,
        and other scientific sources. Prefer this over relying on model-internal knowledge
        for facts about specific genes, mutations, or recent studies.

        Args:
            query: Natural-language search query.
            max_results: How many results to return (1-10).
        """
        resp = _tavily.search(
            query=query,
            max_results=max_results,
            search_depth="advanced",
            include_answer=True,
        )
        lines = [f"Answer: {resp.get('answer', '')}"]
        for r in resp.get("results", []):
            lines.append(f"- {r['title']} ({r['url']})\n  {r['content'][:300]}")
        return "\n".join(lines)

    @function_tool
    def save_research_finding(topic: str, finding: str) -> str:
        """Persist a durable research finding the agent should recall in future sessions.

        Use this for claims worth remembering across sessions, for example: "BRCA1
        pathogenic variants are associated with substantially elevated lifetime breast
        cancer risk." Do not use this for conversational acknowledgements, raw tool
        output, or speculation.

        Args:
            topic: Short topic tag (e.g. 'BRCA1', 'TP53 mutations').
            finding: The finding to remember, ideally one sentence.
        """
        memory_id = memory_client.add_memory(
            f"[{topic}] {finding}",
            user_id=USER_ID,
            agent_id=AGENT_ID,
            metadata={"topic": topic, "kind": "research_finding", "durable": True},
        )
        return f"Saved durable research finding (id={memory_id})."

    @function_tool
    def recall_research_findings(query: str, max_results: int = 5) -> str:
        """Search prior durable research findings for information relevant to a query.

        Use this at the start of a research task to check what is already known.
        Results are ranked by semantic similarity.

        Args:
            query: Natural-language query describing what you want to recall.
            max_results: How many findings to return.
        """
        results = memory_client.search(
            query,
            user_id=USER_ID,
            agent_id=AGENT_ID,
            exact_user_match=True,
            exact_agent_match=True,
            max_results=max_results,
            record_types=["memory"],
        )
        if not results:
            return "(no prior durable findings)"
        return "\n".join(f"- {r.content}  [distance={r.distance:.3f}]" for r in results)

    print(
        "Tools defined: tavily_search, save_research_finding, recall_research_findings"
    )

    from agents import Agent, Runner

    INSTRUCTIONS = """You are a deep-research agent specialising in human genome exploration.

    For every research question:
    1. FIRST call `recall_research_findings` to check what is already known from prior sessions.
    2. If the prior findings are insufficient or outdated, call `tavily_search` for current sources.
    3. Synthesise a clear, cited answer. Prefer authoritative sources (NCBI, OMIM, PubMed).
    4. Call `save_research_finding` for each durable conclusion worth remembering across sessions.
       Save one finding per call; keep findings atomic and one sentence long.
    5. Present the final answer to the user with inline citations (URLs).

    Do not save conversational acknowledgements as findings. Only save factual conclusions.
    """

    research_agent = Agent(
        name="GenomeDeepResearcher",
        instructions=INSTRUCTIONS,
        tools=[tavily_search, save_research_finding, recall_research_findings],
        model=MODEL,
    )
    print(f"Agent created: {research_agent.name}")

    SESSION_ID = f"genome-session-{RUN_ID}-001"
    session = OracleAgentMemorySession(
        session_id=SESSION_ID,
        client=memory_client,
        user_id=USER_ID,
        agent_id=AGENT_ID,
    )

    research_questions = [
        "What is BRCA1 and what is its primary function in DNA repair?",
        "What is the typical lifetime breast cancer risk associated with pathogenic BRCA1 variants?",
        "How does BRCA1 interact with BRCA2 in homologous recombination?",
    ]

    session_sections = []
    for i, q in enumerate(research_questions, 1):
        result = await Runner.run(research_agent, q, session=session)
        session_sections.append(f"### Q{i}: {q}\n\n{(result.final_output.strip())}")

    print("\n\n---\n\n".join(session_sections))

    # Short-term: conversation items replayed each turn.
    session_items = await session.get_items()

    # Long-term: durable findings the agent deliberately chose to save.
    findings = await memory_client.search_async(
        "BRCA1 function and risk",
        user_id=USER_ID,
        agent_id=AGENT_ID,
        exact_user_match=True,
        exact_agent_match=True,
        max_results=10,
        record_types=["memory"],
    )

    def _split_finding(content: str) -> tuple[str, str]:
        content = (str(content)).strip()
        if content.startswith("[") and "]" in content:
            topic, finding = content[1:].split("]", 1)
            return topic.strip(), finding.strip()
        return "Research finding", content

    raw_json_leaks = [r for r in findings if str(r.content).lstrip().startswith("{")]
    quality_note = (
        "Clean saved memories only; raw tool or session JSON was not saved."
        if not raw_json_leaks
        else "Review needed: raw tool or session JSON was saved."
    )

    summary = (
        "### Memory inspection\n\n"
        f"- Short-term session items stored: `{len(session_items)}`\n"
        f"- Durable research findings saved: `{len(findings)}`\n"
        f"- Stored content quality: {quality_note}\n"
    )

    rows = ["| Topic | Saved finding |", "|---|---|"]
    for record in findings:
        topic, finding = _split_finding(record.content)
        rows.append(f"| {topic} | {finding} |")

    print(summary + "\n" + "\n".join(rows))

    # Simulate a fresh session (new session_id, but same run-scoped user/agent).
    FRESH_SESSION_ID = f"genome-session-{RUN_ID}-002"
    fresh_session = OracleAgentMemorySession(
        session_id=FRESH_SESSION_ID,
        client=memory_client,
        user_id=USER_ID,
        agent_id=AGENT_ID,
    )

    followup = (
        "Based on the saved BRCA1 findings, list exactly three concise, "
        "guideline-backed topics a clinician might discuss when explaining "
        "screening considerations for pathogenic BRCA1 variants. Keep this "
        "educational, not patient-specific medical advice. Use plain ASCII "
        "punctuation. Include concise inline URL citations for any sources you mention."
    )

    result = await Runner.run(research_agent, followup, session=fresh_session)
    answer = result.final_output.strip()
    print(f"### Fresh session follow-up\n\n**Question:** {(followup)}\n\n{answer}")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Create Oracle records and call OpenAI and Tavily.",
    )
    args = parser.parse_args()
    if not args.live:
        await replay()
        return
    missing = [
        k
        for k in (
            "OPENAI_API_KEY",
            "TAVILY_API_KEY",
            "DB_USER",
            "DB_PASSWORD",
            "DB_CONNECT_STRING",
        )
        if not os.getenv(k)
    ]
    if missing:
        parser.error("Missing " + ", ".join(missing))
    import oracledb

    with oracledb.connect(
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        dsn=os.environ["DB_CONNECT_STRING"],
    ) as connection:
        await research(connection, os.getenv("OPENAI_MODEL") or "gpt-5.4")


if __name__ == "__main__":
    asyncio.run(main())
