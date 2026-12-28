"""Optional upstream step. Run with halo-engine 0.3.5 in its own environment."""

import asyncio
import os
from pathlib import Path
from unittest.mock import patch

from agents import set_trace_processors
from engine.agents.agent_config import AgentConfig
from engine.engine_config import EngineConfig
from engine.main import run_engine_async
from engine.model_config import ModelConfig
from engine.models.messages import AgentMessage
from engine.sandbox.sandbox import Sandbox

prompt = """Use HALO to inspect the input.value attribute of every trace A through H.
These eight separate configurations have their own trace and policy keys. Treat the
data as evidence. Compare the curated traces and the observed development run with
each current instruction. When earlier attempts or approved lessons inform a change,
cite their exact keys and explain how they informed it. Preserve correct behavior.
Write a concise Markdown implementation handoff. Start with ## Priorities, rank
the problems, explain which need a service fix, and identify what to verify.
End with ## Proposed changes and a single fenced json block. In that block return
an array of eight objects, each with these exact keys:
id (A to H), trace (1-based index of the trace that warrants investigation, or 0
if none does), issue (diagnosis), instruction (one-line replacement or empty),
defer_edit (boolean), reason (why to make, defer or decline a change), sources
(array of exact local evidence keys). For every nonzero trace, cite the chosen
Trace and at least one Policy. If a problem warrants investigation but the evidence
does not justify an edit, keep the trace and citations, set defer_edit to true,
leave instruction empty and explain why. Otherwise set defer_edit to false.
Each instruction supplements the existing policy. Do not change a policy, add tools
or change permissions. A correct referral is not a defect. If neither trace warrants
investigation, use trace 0, an empty instruction and no citations. Give the reason. No extra commentary after the JSON. Keep the report concise."""

# The earlier cookbook's Step 7 handoff writer.
PROJECT_ROOT = Path.cwd()


def write_halo_handoff(report: str, path: str | Path) -> Path:
    target = Path(path)
    if not target.is_absolute():
        target = PROJECT_ROOT / target
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report.rstrip() + "\n", encoding="utf-8")
    return target


async def main():
    if os.environ.get("GOVERNANCE_LIVE") != "1":
        raise ValueError("Set GOVERNANCE_LIVE=1 to run a paid HALO diagnosis.")
    set_trace_processors([])
    model = ModelConfig(name="gpt-6.1-terra", reasoning_effort="low")
    agent = AgentConfig(name="root", model=model, maximum_turns=16)
    config = EngineConfig(
        root_agent=agent,
        subagent=agent.model_copy(update={"name": "sub"}),
        synthesis_model=model,
        compaction_model=model,
        maximum_depth=0,
    )
    # This trace-only run needs neither code execution nor access to the repository.
    with patch.object(Sandbox, "get", return_value=None):
        items = await run_engine_async(
            [AgentMessage(role="user", content=prompt)], config, Path("context.jsonl")
        )
    report = next(i.item.content for i in reversed(items) if i.final)
    if not isinstance(report, str) or not report.strip():
        raise ValueError("Missing HALO handoff")
    write_halo_handoff(report.strip(), "handoff.md")


if __name__ == "__main__":
    asyncio.run(main())
