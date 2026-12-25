"""Investigate a GitHub issue in an isolated Agents API sandbox."""

from __future__ import annotations

import asyncio
import os
import stat
import sys
from pathlib import Path
from typing import Any

import docker
from docker.models.containers import Container
from openai import AsyncOpenAI, NotFoundError

INSTRUCTIONS = """\
Investigate GitHub issues by inspecting the repository and reproducing problems when practical.
Identify the likely cause and recommend the smallest fix.
Write your findings to /workspace/investigation.md.
Do not edit source files or contact external services.
"""


def start_executor(workspace: Path, environment_id: str, remote_url: str) -> Container:
    return docker.from_env().containers.run(
        os.environ.get("AGENTS_SANDBOX_IMAGE", "agent-api-sandbox:latest"),
        [
            "codex",
            "exec-server",
            "--remote",
            remote_url,
            "--environment-id",
            environment_id,
        ],
        environment={"CODEX_API_KEY": os.environ["OPENAI_EXECUTOR_API_KEY"]},
        volumes={str(workspace.resolve()): {"bind": "/workspace", "mode": "rw"}},
        detach=True,
        auto_remove=True,
    )


def read_report(workspace: Path) -> str:
    """Read a regular report file after the executor has stopped."""
    report = workspace / "investigation.md"

    def open_report(path: str, flags: int) -> int:
        # Where supported, refuse links and avoid blocking on a named pipe.
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        return os.open(path, flags)

    try:
        expected = report.lstat()
        if not stat.S_ISREG(expected.st_mode):
            raise RuntimeError(
                "Expected /workspace/investigation.md to be a regular file."
            )
        with open(report, encoding="utf-8", opener=open_report) as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(
                expected, opened
            ):
                raise RuntimeError("/workspace/investigation.md changed during open.")
            return stream.read()
    except FileNotFoundError as error:
        raise RuntimeError(
            "The agent did not create /workspace/investigation.md."
        ) from error
    except OSError as error:
        raise RuntimeError("Could not read /workspace/investigation.md.") from error


async def investigate_issue(issue: dict[str, Any], workspace: Path) -> dict[str, Any]:
    container: Container | None = None
    async with AsyncOpenAI() as client:
        session = await client.beta.agents.sessions.create(
            agent={
                "model": os.environ.get("OPENAI_MODEL", "gpt-6.2-sol"),
                "instructions": INSTRUCTIONS,
                "reasoning": {"effort": "high"},
            },
            environment={"type": "self_hosted", "workspace_directory": "/workspace"},
        )

        try:
            environment = session.environment
            if environment.type != "self_hosted":
                raise RuntimeError("Expected a self-hosted execution environment.")
            container = await asyncio.to_thread(
                start_executor, workspace, environment.id, environment.remote_url
            )
            prompt = f"""\
Investigate GitHub issue #{issue.get("number", "?")}: {issue["title"]}

{issue.get("body", "")}

Inspect /workspace, run relevant tests, identify the root cause, and write
/workspace/investigation.md with your findings and a proposed fix.
"""
            parts: list[str] = []
            async with client.beta.agents.sessions.stream(
                session.id, input=prompt
            ) as events:
                async for event in events:
                    if event.type == "agent.session.turn.output_text.delta":
                        parts.append(event.delta)
                    elif (
                        event.type == "agent.session.turn.output_text.done"
                        and not parts
                    ):
                        parts.append(event.text)
                    if event.type in {
                        "agent.session.expired",
                        "agent.session.environment.expired",
                    }:
                        raise RuntimeError(f"Agent session expired: {event.type}")
                    if event.type in {
                        "agent.session.failed",
                        "agent.session.turn.failed",
                        "error",
                    }:
                        raise RuntimeError(
                            f"Issue investigation failed: {event.to_dict()}"
                        )
                    if event.type == "agent.session.turn.cancelled":
                        raise RuntimeError("Issue investigation was cancelled.")
        finally:
            original_error = sys.exception()
            cleanup_errors: list[Exception] = []
            try:
                if container is not None:
                    await asyncio.to_thread(container.remove, force=True)
            except docker.errors.NotFound:
                pass
            except Exception as error:
                cleanup_errors.append(error)
            try:
                await client.beta.agents.sessions.delete(session.id)
            except NotFoundError:
                pass
            except Exception as error:
                cleanup_errors.append(error)
            if original_error is not None:
                for error in cleanup_errors:
                    original_error.add_note(
                        f"Cleanup for session {session.id}: {error}"
                    )
            elif cleanup_errors:
                raise ExceptionGroup(
                    f"Could not clean up session {session.id} and its sandbox",
                    cleanup_errors,
                )

    return {
        "issue_number": issue.get("number"),
        "session_id": session.id,
        "summary": "".join(parts),
        "findings": read_report(workspace),
    }
