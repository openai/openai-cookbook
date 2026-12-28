"""Investigate a GitHub issue in an isolated Agents API sandbox."""

from __future__ import annotations

import asyncio
import os
import stat
import sys
from collections.abc import Coroutine
from pathlib import Path
from typing import Any
from uuid import uuid4

import docker
from docker.errors import NotFound as ContainerNotFound
from docker.models.containers import Container
from openai import AsyncOpenAI, NotFoundError

WORKSPACE = "/workspace"
EXECUTOR_START_TIMEOUT = 60
INSTRUCTIONS = """\
Investigate GitHub issues by inspecting the repository and reproducing problems when practical.
Identify the likely cause and recommend the smallest fix.
Write your findings to {report_path}.
Do not edit source files or contact external services.
"""


def new_report_path(workspace: Path) -> Path:
    """Choose an unused filename without following links in the checkout."""
    while True:
        report = workspace / f"investigation-{uuid4().hex}.md"
        try:
            report.lstat()
        except FileNotFoundError:
            return report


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
        volumes={str(workspace.resolve()): {"bind": WORKSPACE, "mode": "rw"}},
        detach=True,
        auto_remove=True,
    )


async def wait_for_executor(client: AsyncOpenAI, session_id: str) -> None:
    """Wait for a new session to be idle before submitting its first input."""
    try:
        async with asyncio.timeout(EXECUTOR_START_TIMEOUT):
            while True:
                session = await client.beta.agents.sessions.retrieve(session_id)
                if session.status == "idle":
                    return
                # Docker can return before the executor connects to the session.
                if session.status == "requires_action":
                    actions = {action.type for action in session.required_actions}
                    if actions == {"environment_connection"}:
                        await asyncio.sleep(1)
                        continue
                raise RuntimeError(
                    f"Cannot start investigation in session state {session.status}."
                )
    except TimeoutError as error:
        raise TimeoutError("Timed out waiting for the executor to connect.") from error


def read_report(report: Path) -> str:
    """Read a regular report file after the executor has stopped."""
    report_path = f"{WORKSPACE}/{report.name}"

    def open_report(path: str, flags: int) -> int:
        # Where supported, refuse links and avoid blocking on a named pipe.
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        return os.open(path, flags)

    try:
        expected = report.lstat()
        if not stat.S_ISREG(expected.st_mode) or expected.st_nlink != 1:
            raise RuntimeError(
                f"Expected {report_path} to be a regular file with one link."
            )
        with open(report, encoding="utf-8", opener=open_report) as stream:
            opened = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_nlink != 1
                or not os.path.samestat(expected, opened)
            ):
                raise RuntimeError(f"{report_path} changed during open.")
            findings = stream.read()
            if not findings.strip():
                raise RuntimeError(f"The agent left {report_path} empty.")
            return findings
    except FileNotFoundError as error:
        raise RuntimeError(f"The agent did not create {report_path}.") from error
    except OSError as error:
        raise RuntimeError(f"Could not read {report_path}.") from error


async def finish_before_cancelling(operation: Coroutine[Any, Any, None]) -> None:
    """Wait for work that must finish before we can release the checkout."""
    task = asyncio.create_task(operation)
    cancellation = None
    while not task.done():
        try:
            # Cancelling this wait leaves the task (and its thread) running.
            await asyncio.wait({task})
        except asyncio.CancelledError as error:
            cancellation = error
    if cancellation is not None and not task.cancelled():
        raise cancellation from task.exception()
    task.result()


async def cleanup_investigation(
    client: AsyncOpenAI,
    session_id: str,
    container: Container | None,
    original_error: BaseException | None,
) -> None:
    cleanup_errors: list[Exception] = []
    try:
        if container is not None:
            await asyncio.to_thread(container.remove, force=True)
    except ContainerNotFound:
        pass
    except Exception as error:
        cleanup_errors.append(error)
    try:
        await client.beta.agents.sessions.delete(session_id)
    except NotFoundError:
        pass
    except Exception as error:
        cleanup_errors.append(error)
    if original_error is not None:
        for error in cleanup_errors:
            original_error.add_note(f"Cleanup for session {session_id}: {error}")
    elif cleanup_errors:
        raise ExceptionGroup(
            f"Could not clean up session {session_id} and its sandbox",
            cleanup_errors,
        )


async def investigate_issue(issue: dict[str, Any], workspace: Path) -> dict[str, Any]:
    report = new_report_path(workspace)
    report_path = f"{WORKSPACE}/{report.name}"
    container: Container | None = None
    async with AsyncOpenAI() as client:
        session = await client.beta.agents.sessions.create(
            agent={
                "model": os.environ.get("OPENAI_MODEL", "gpt-6.2-sol"),
                "instructions": INSTRUCTIONS.format(report_path=report_path),
                "reasoning": {"effort": "high"},
            },
            environment={"type": "self_hosted", "workspace_directory": WORKSPACE},
        )

        async def launch_executor() -> None:
            nonlocal container
            environment = session.environment
            if environment.type != "self_hosted":
                raise RuntimeError("Expected a self-hosted execution environment.")
            container = await asyncio.to_thread(
                start_executor, workspace, environment.id, environment.remote_url
            )

        try:
            # Keep the container handle for cleanup if startup finishes late.
            await finish_before_cancelling(launch_executor())
            await wait_for_executor(client, session.id)
            prompt = f"""\
Investigate GitHub issue #{issue.get("number", "?")}: {issue["title"]}

{issue.get("body", "")}

Inspect {WORKSPACE}, run relevant tests, identify the root cause, and write
{report_path} with your findings and a proposed fix.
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
                        "agent.session.environment.failed",
                        "agent.session.turn.failed",
                        "error",
                    }:
                        raise RuntimeError(
                            f"Issue investigation failed: {event.to_dict()}"
                        )
                    if event.type == "agent.session.turn.cancelled":
                        raise RuntimeError("Issue investigation was cancelled.")
        finally:
            await finish_before_cancelling(
                cleanup_investigation(client, session.id, container, sys.exception())
            )

    return {
        "issue_number": issue.get("number"),
        "session_id": session.id,
        "summary": "".join(parts),
        "findings": read_report(report),
    }
