# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "openai>=3.72.0",
#     "blaxel>=0.4.30",
# ]
# ///

"""Run an Agents API task in a Blaxel sandbox and clean up both resources."""

import asyncio
import os
import sys
from pathlib import Path

from blaxel.core.sandbox import SandboxInstance, sanitize_sandbox_name
from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[5]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sandbox import WORKSPACE, install_executor, start_executor

from examples.agents_api.executor_connection import wait_for_executor

BRIEF = "Migrate a synchronous Python service to async without changing its API.\n"


async def main() -> None:
    executor_key = os.environ["OPENAI_EXECUTOR_API_KEY"]
    async with AsyncOpenAI(timeout=360) as client:
        session = await client.beta.agents.sessions.create(
            agent={"model": "gpt-6.2-sol"},
            environment={"type": "self_hosted", "workspace_directory": WORKSPACE},
        )
        sandbox = None
        print(f"Session: {session.id}", flush=True)
        try:
            if session.environment.type != "self_hosted":
                raise RuntimeError("Expected a self-hosted environment")
            async with asyncio.timeout(360):
                name = sanitize_sandbox_name(f"agents-api-{session.id[-12:]}")
                print(f"Creating sandbox: {name}", flush=True)
                sandbox = await SandboxInstance.create(
                    {
                        "name": name,
                        "image": "blaxel/node:latest",
                        "region": os.environ.get("BL_REGION", "us-pdx-1"),
                        "ttl": "10m",
                    }
                )
                print(f"Sandbox: {sandbox.metadata.name}", flush=True)
                await install_executor(sandbox)
                await sandbox.fs.write(f"{WORKSPACE}/brief.txt", BRIEF)
                await start_executor(
                    sandbox,
                    session.environment.remote_url,
                    session.environment.id,
                    executor_key,
                )

                await wait_for_executor(client, session.id)
                async with client.beta.agents.sessions.stream(
                    session.id,
                    input="Read brief.txt and write a five-step migration plan to plan.md.",
                ) as events:
                    completed = False
                    async for event in events:
                        if event.type in {
                            "agent.session.turn.completed",
                            "agent.session.turn.failed",
                            "agent.session.turn.cancelled",
                        }:
                            if event.turn.subagent_id is not None:
                                continue
                            if event.type != "agent.session.turn.completed":
                                raise RuntimeError(f"Agent failed: {event.type}")
                            # Keep reading until the session is idle or reports a failure.
                            completed = True
                        elif event.type in {
                            "error",
                            "agent.session.environment.failed",
                            "agent.session.environment.expired",
                            "agent.session.expired",
                            "agent.session.failed",
                        }:
                            raise RuntimeError(f"Agent failed: {event.type}")
                        elif event.type == "agent.session.turn.output_text.delta":
                            print(event.delta, end="", flush=True)
                    if not completed:
                        raise RuntimeError("Stream ended without a completed turn")

                plan = await sandbox.fs.read(f"{WORKSPACE}/plan.md")
                if not plan.strip():
                    raise RuntimeError("The agent did not write a migration plan")
                print(f"\n\nplan.md:\n{plan}")
        finally:
            try:
                if sandbox is not None:
                    async with asyncio.timeout(30):
                        await SandboxInstance.delete(sandbox.metadata.name)
            finally:
                async with asyncio.timeout(30):
                    await client.beta.agents.sessions.delete(session.id)


if __name__ == "__main__":
    asyncio.run(main())
