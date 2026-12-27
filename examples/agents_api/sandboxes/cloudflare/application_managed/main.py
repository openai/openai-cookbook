# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=3.72.0", "httpx>=0.29.0"]
# ///

"""Provision a Cloudflare sandbox through your Worker, without webhooks."""

import asyncio
import os
import sys
from pathlib import Path

import httpx
from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[5]))
from examples.agents_api.executor_connection import wait_for_executor


async def main() -> None:
    async with (
        AsyncOpenAI(timeout=360) as client,
        httpx.AsyncClient(
            base_url=os.environ["CLOUDFLARE_SANDBOX_WORKER_URL"],
            headers={"Authorization": f"Bearer {os.environ['SANDBOX_CONTROL_TOKEN']}"},
            timeout=180,
        ) as worker,
    ):
        session = await client.beta.agents.sessions.create(
            agent={"model": "gpt-6.2-sol"},
            environment={"type": "self_hosted", "workspace_directory": "/workspace"},
        )
        print(f"Session: {session.id}", flush=True)
        path = f"/sandboxes/{session.id}"
        try:
            if session.environment.type != "self_hosted":
                raise RuntimeError("Expected a self-hosted environment")
            async with asyncio.timeout(360):
                response = await worker.post(
                    path,
                    json={
                        "environment_id": session.environment.id,
                        "remote_url": session.environment.remote_url,
                    },
                )
                response.raise_for_status()
                print(f"Sandbox: {session.id}", flush=True)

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

                response = await worker.get(f"{path}/plan")
                response.raise_for_status()
                plan = response.text
                if not plan.strip():
                    raise RuntimeError("The agent did not write a migration plan")
                print(f"\n\nplan.md:\n{plan}")
        finally:
            try:
                async with asyncio.timeout(30):
                    response = await worker.delete(path)
                    response.raise_for_status()
            finally:
                async with asyncio.timeout(30):
                    await client.beta.agents.sessions.delete(session.id)


if __name__ == "__main__":
    asyncio.run(main())
