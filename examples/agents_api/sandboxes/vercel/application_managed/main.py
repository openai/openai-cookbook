# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "openai>=3.72.0",
#     "vercel>=0.13.5",
# ]
# ///

"""Run an Agents API task in a Vercel sandbox and clean up both resources."""

import asyncio
import os
import shlex
import sys
from pathlib import Path

from openai import AsyncOpenAI
from vercel.sandbox import create_sandbox

sys.path.insert(0, str(Path(__file__).resolve().parents[5]))
from examples.agents_api.executor_connection import wait_for_executor

WORKSPACE = "/vercel/sandbox/workspace"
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
            executor_args = [
                "exec-server",
                "--remote",
                session.environment.remote_url,
                "--environment-id",
                session.environment.id,
            ]
            async with asyncio.timeout(360):
                sandbox = await create_sandbox(
                    name=f"agents-api-{session.id[-12:]}",
                    execution_time_limit=600,
                    persistent=False,
                )
                print(f"Sandbox: {sandbox.name}", flush=True)
                setup = await sandbox.run_process(
                    "bash",
                    [
                        "-lc",
                        f"mkdir -p {WORKSPACE} && npm install --prefix /vercel/sandbox/.codex-runtime @openai/codex@alpha",
                    ],
                    kill_after=180,
                    capture_output=True,
                )
                if setup.returncode != 0:
                    raise RuntimeError("Executor installation failed")
                await sandbox.fs.write_text(f"{WORKSPACE}/brief.txt", BRIEF)
                command = shlex.join(
                    [
                        "/vercel/sandbox/.codex-runtime/node_modules/.bin/codex",
                        *executor_args,
                    ]
                )
                await sandbox.create_process(
                    "bash",
                    ["-lc", f"cd {WORKSPACE} && exec {command}"],
                    env={"CODEX_API_KEY": executor_key},
                    kill_after=600,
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

                plan = await sandbox.fs.read_text(f"{WORKSPACE}/plan.md")
                if not plan.strip():
                    raise RuntimeError("The agent did not write a migration plan")
                print(f"\n\nplan.md:\n{plan}")
        finally:
            try:
                if sandbox is not None:
                    async with asyncio.timeout(30):
                        await sandbox.destroy()
            finally:
                async with asyncio.timeout(30):
                    await client.beta.agents.sessions.delete(session.id)


if __name__ == "__main__":
    asyncio.run(main())
