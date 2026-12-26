# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "openai>=3.13.0",
# ]
# ///

"""Build and test an iOS project with an Agents API session on a Mac.

Creates a self-hosted session, starts `codex exec-server` on this machine,
adds MobileBuildMCP as a stdio MCP server, and cleans up both resources.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from openai import AsyncOpenAI

DEFAULT_MODEL = "gpt-5.6-sol"
DEFAULT_MCP_PACKAGE = "mobilebuildmcp@2.7.1"
STREAM_TIMEOUT_SECONDS = 600.0
SESSION_DELETE_TIMEOUT_SECONDS = 30.0


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} before running this example")
    return value


def _workspace() -> str:
    raw = os.environ.get("WORKSPACE", "").strip() or str(Path.cwd())
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise RuntimeError(f"WORKSPACE is not a directory: {path}")
    return str(path)


def _build_prompt(workspace: str) -> str:
    scheme = os.environ.get("IOS_SCHEME", "").strip()
    scheme_line = (
        f"Use scheme `{scheme}` when a scheme is required.\n"
        if scheme
        else "Discover the app scheme from the project before building.\n"
    )
    return (
        f"You are on macOS with Xcode. The iOS project is under `{workspace}`.\n"
        f"{scheme_line}"
        "Use the MobileBuildMCP tools to list simulators, build for an iOS "
        "Simulator, and run the project's tests. "
        "Report the scheme, simulator, build result, and test summary. "
        "Do not change signing settings."
    )


def _mobilebuildmcp_tool() -> dict:
    package = os.environ.get("MOBILEBUILDMCP_PACKAGE", DEFAULT_MCP_PACKAGE).strip()
    npx = shutil.which("npx")
    if npx is None:
        raise RuntimeError("npx is not on PATH; install Node.js 18 or later")
    # Agents API stdio MCP: absolute command, package pinned by version.
    # See https://developers.openai.com/api/docs/guides/agents-api/tools/mcp
    return {
        "type": "mcp",
        "server_label": "MobileBuildMCP",
        "transport": {
            "type": "stdio",
            "command": npx,
            "args": ["-y", package, "mcp"],
            "cwd": _workspace(),
        },
        "required": True,
    }


def start_exec_server(
    *,
    remote_url: str,
    environment_id: str,
    executor_key: str,
    workspace: str,
) -> subprocess.Popen[str]:
    codex = shutil.which("codex")
    if codex is None:
        raise RuntimeError(
            "codex is not on PATH; install the Codex CLI before running this example"
        )
    command = [
        codex,
        "exec-server",
        "--remote",
        remote_url,
        "--environment-id",
        environment_id,
    ]
    print("starting exec-server:")
    print(f"  {' '.join(command)}")
    env = os.environ.copy()
    env["CODEX_API_KEY"] = executor_key
    # Keep the application OPENAI_API_KEY out of the executor process.
    env.pop("OPENAI_API_KEY", None)
    return subprocess.Popen(
        command,
        cwd=workspace,
        env=env,
        text=True,
    )


def stop_exec_server(process: subprocess.Popen[str] | None) -> None:
    if process is None:
        return
    if process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


async def stream_turn(client: AsyncOpenAI, session_id: str, prompt: str) -> None:
    print("\nagent output:\n")
    async with client.beta.agents.sessions.stream(session_id, input=prompt) as events:
        async for event in events:
            if event.type == "agent.session.environment.connected":
                print("environment connected", flush=True)
            if event.type == "agent.session.environment.failed":
                raise RuntimeError(f"environment failed: {event.environment.error}")
            if event.type == "agent.session.turn.failed":
                error = (
                    event.turn.error.message
                    if event.turn.error is not None
                    else "unknown error"
                )
                raise RuntimeError(f"session turn failed: {error}")
            if event.type == "agent.session.turn.cancelled":
                raise RuntimeError("session turn was cancelled")
            if event.type == "agent.session.failed":
                raise RuntimeError(f"session failed: {event.to_dict()}")
            if event.type == "error":
                raise RuntimeError(event.error.message)
            if event.type == "agent.session.turn.output_text.delta":
                print(event.delta, end="", flush=True)
    print()


async def main() -> int:
    api_key = _require_env("OPENAI_API_KEY")
    executor_key = _require_env("OPENAI_EXECUTOR_API_KEY")
    workspace = _workspace()
    model = os.environ.get("AGENT_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    prompt = _build_prompt(workspace)

    process: subprocess.Popen[str] | None = None
    session_id: str | None = None

    async with AsyncOpenAI(api_key=api_key, timeout=360) as client:
        try:
            async with asyncio.timeout(STREAM_TIMEOUT_SECONDS):
                session = await client.beta.agents.sessions.create(
                    agent={
                        "model": model,
                        "instructions": (
                            "You are a helpful iOS coding agent on macOS with Xcode. "
                            "Prefer MobileBuildMCP tools for build, test, launch, and "
                            "screenshot work when they are available."
                        ),
                        "tools": [_mobilebuildmcp_tool()],
                    },
                    environment={
                        "type": "self_hosted",
                        "workspace_directory": workspace,
                    },
                )
                session_id = session.id
                environment = session.environment
                if environment.type != "self_hosted":
                    raise RuntimeError(
                        f"expected self_hosted environment, got {environment.type}"
                    )
                print(f"session: {session.id}")
                print(f"environment id: {environment.id}")
                print(f"workspace: {workspace}")

                process = start_exec_server(
                    remote_url=environment.remote_url,
                    environment_id=environment.id,
                    executor_key=executor_key,
                    workspace=workspace,
                )
                await stream_turn(client, session.id, prompt)

                final_session = await client.beta.agents.sessions.retrieve(session.id)
                print(f"final status: {final_session.status}")
                return 0 if final_session.status == "idle" else 2
        finally:
            stop_exec_server(process)
            if session_id is not None:
                try:
                    async with asyncio.timeout(SESSION_DELETE_TIMEOUT_SECONDS):
                        await client.beta.agents.sessions.delete(session_id)
                except Exception as error:  # noqa: BLE001 - cleanup must not hide the main failure
                    print(f"session cleanup failed: {error}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
