from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.run_migration_agent import (
    AGENT_INSTRUCTIONS,
    DEFAULT_MIGRATION_TASKS,
    DEFAULT_MODEL,
    DEVELOPER_INSTRUCTIONS,
    MigrationResult,
    build_agent,
    build_manifest,
    create_sandbox,
)

EXAMPLE_ROOT = Path(__file__).resolve().parents[1]


def run_in_fixture(repo_path: Path, command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=repo_path,
        check=False,
        text=True,
        capture_output=True,
    )


def test_repo_fixtures_start_with_passing_legacy_tests() -> None:
    for task in DEFAULT_MIGRATION_TASKS:
        result = run_in_fixture(
            task.repo_path,
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        )

        assert result.returncode == 0, result.stdout + result.stderr


def test_repo_fixtures_pass_compile_check() -> None:
    for task in DEFAULT_MIGRATION_TASKS:
        result = run_in_fixture(
            task.repo_path,
            [sys.executable, "-m", "compileall", "-q", "."],
        )

        assert result.returncode == 0, result.stdout + result.stderr


def test_migration_manifest_mounts_repo_and_agent_instructions() -> None:
    manifest = build_manifest(DEFAULT_MIGRATION_TASKS[0])

    assert manifest.root == "/workspace"
    assert "repo" in manifest.entries
    assert "migration_agent/AGENTS.md" in manifest.entries


def test_agent_uses_the_task_manifest_and_offline_instructions() -> None:
    manifest = build_manifest(DEFAULT_MIGRATION_TASKS[0])
    agent = build_agent(model=DEFAULT_MODEL, manifest=manifest)

    assert agent.default_manifest is manifest
    assert AGENT_INSTRUCTIONS in agent.instructions
    assert DEVELOPER_INSTRUCTIONS in agent.instructions
    assert {capability.type for capability in agent.capabilities} == {"shell", "filesystem"}
    assert agent.output_type is MigrationResult


def test_docker_runs_with_networking_disabled() -> None:
    manifest = build_manifest()
    with (
        patch("src.run_migration_agent.docker_from_env"),
        patch("src.run_migration_agent.DockerSandboxClient") as provider,
    ):
        create = provider.return_value.create = AsyncMock()
        asyncio.run(create_sandbox("docker", manifest, docker_image="python:3.14-slim"))

    create.assert_awaited_once()
    assert create.await_args.kwargs["manifest"] is manifest
    assert create.await_args.kwargs["options"].network_mode == "none"


def test_missing_optional_backend_explains_the_local_alternative() -> None:
    with (
        patch("src.run_migration_agent.find_spec", return_value=None),
        pytest.raises(SystemExit, match="--backend docker"),
    ):
        asyncio.run(create_sandbox("e2b", build_manifest(), docker_image="unused"))
