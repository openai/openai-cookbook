# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "openai>=3.72.0",
# ]
# ///

"""Run with uv run test_docker_lifecycle.py. Set RUN_LIVE_DOCKER=1 for a paid run."""

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


def load_example():
    path = Path(__file__).with_name("main.py")
    spec = importlib.util.spec_from_file_location("docker_example", path)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", sys.path.copy()):
        spec.loader.exec_module(module)
    return module


def turn(status, child=None):
    return SimpleNamespace(
        type=f"agent.session.turn.{status}", turn=SimpleNamespace(subagent_id=child)
    )


async def stream(*events):
    for event in events:
        yield event


class ContainerCleanupTests(unittest.TestCase):
    def setUp(self):
        self.example = load_example()
        self.run = self.enterContext(patch.object(self.example.subprocess, "run"))
        self.missing = "Error response from daemon: No such container: sandbox"

    def test_start_timeout_before_container_is_visible(self):
        state = self.example._DOCKER_PROVISIONING
        token = state.set(self.example._DockerProvisioning("sandbox"))
        self.addCleanup(state.reset, token)
        self.run.side_effect = [
            subprocess.TimeoutExpired(
                "docker run", self.example.DOCKER_EXECUTOR_START_TIMEOUT_SECONDS
            ),
            subprocess.CompletedProcess([], 0, "", self.missing),
            subprocess.CompletedProcess([], 1, "", self.missing),
            subprocess.CompletedProcess([], 0, "sandbox", ""),
        ]
        with (
            patch.object(self.example.shutil, "which", return_value="docker"),
            patch.object(self.example, "build_docker_image"),
            patch.object(self.example.time, "sleep"),
            self.assertRaisesRegex(RuntimeError, "Command exceeded"),
        ):
            self.example.start_docker_sandbox("test", "env", "https://example.invalid")
        self.assertEqual(
            [call.args[0] for call in self.run.call_args_list[1:]],
            [["docker", "rm", "-f", "sandbox"]] * 3,
        )

    def test_normal_cleanup_accepts_already_removed_container(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, "", self.missing)
        self.example.remove_container("sandbox")
        self.run.assert_called_once()

    def test_missing_container_does_not_extend_cleanup_deadline(self):
        self.run.return_value = subprocess.CompletedProcess([], 1, "", self.missing)
        with patch.object(self.example, "time") as clock:
            deadline = self.example.DOCKER_CLEANUP_TIMEOUT_SECONDS
            clock.monotonic.side_effect = lambda: deadline if clock.sleep.called else 0
            with self.assertRaisesRegex(RuntimeError, "Could not confirm cleanup"):
                self.example.remove_container("sandbox", wait_for_creation=True)
        self.run.assert_called_once()

    def test_other_docker_errors_are_not_retried(self):
        self.run.return_value = subprocess.CompletedProcess(
            [], 1, "", "Permission denied"
        )
        with self.assertRaisesRegex(RuntimeError, "Permission denied"):
            self.example.remove_container("sandbox", wait_for_creation=True)
        self.run.assert_called_once()


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.example = load_example()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "OPENAI_API_KEY": "test",
                    "OPENAI_EXECUTOR_API_KEY": "test",
                },
            )
        )
        client = self.enterContext(
            patch.object(self.example, "AsyncOpenAI")
        ).return_value.__aenter__.return_value
        self.sessions = client.beta.agents.sessions
        self.sessions.create = AsyncMock(
            return_value=SimpleNamespace(
                id="session",
                environment=SimpleNamespace(
                    type="self_hosted", id="env", remote_url="https://example.invalid"
                ),
            )
        )
        self.sessions.delete = AsyncMock()
        self.sessions.retrieve = AsyncMock(return_value=SimpleNamespace(status="idle"))
        self.sessions.stream = MagicMock()
        self.enter_stream = self.sessions.stream.return_value.__aenter__
        self.enterContext(
            patch.object(self.example, "start_docker_sandbox", return_value="sandbox")
        )
        self.enterContext(patch.object(self.example, "ensure_container_running"))
        self.stop = self.enterContext(patch.object(self.example, "remove_container"))

    def check_cleanup(self):
        self.stop.assert_called_once_with("sandbox")
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_successful_run(self):
        self.enter_stream.return_value = stream(
            turn("completed", "child"),
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        )
        self.assertEqual(await self.example.main(), 0)
        self.check_cleanup()

    async def test_wait_for_executor_before_streaming(self):
        connecting = SimpleNamespace(
            status="requires_action",
            required_actions=[SimpleNamespace(type="environment_connection")],
        )
        idle = SimpleNamespace(status="idle")
        self.sessions.retrieve.side_effect = [connecting, connecting, idle, idle]
        self.enter_stream.return_value = stream(turn("completed"))
        with patch.object(self.example.asyncio, "sleep") as sleep:
            self.assertEqual(await self.example.main(), 0)
        self.assertEqual(sleep.await_count, 2)
        self.sessions.stream.assert_called_once()
        self.check_cleanup()

    async def test_unexpected_action_does_not_start_a_turn(self):
        self.enter_stream.return_value = stream(turn("completed"))
        self.sessions.retrieve.return_value = SimpleNamespace(
            status="requires_action",
            required_actions=[SimpleNamespace(type="approval")],
        )
        with self.assertRaisesRegex(RuntimeError, "requires_action"):
            await self.example.main()
        self.sessions.stream.assert_not_called()
        self.check_cleanup()

    async def test_connection_timeout_cleans_up_without_streaming(self):
        self.sessions.retrieve.return_value = SimpleNamespace(
            status="requires_action",
            required_actions=[SimpleNamespace(type="environment_connection")],
        )
        with (
            patch.object(self.example, "STREAM_NO_PROGRESS_TIMEOUT_SECONDS", 0),
            self.assertRaisesRegex(RuntimeError, "Timed out waiting"),
        ):
            await self.example.main()
        self.sessions.stream.assert_not_called()
        self.check_cleanup()

    async def test_child_completion_without_parent_cannot_succeed(self):
        self.enter_stream.return_value = stream(turn("completed", "child"))
        with self.assertRaisesRegex(RuntimeError, "without a completed turn"):
            await self.example.main()
        self.sessions.retrieve.assert_awaited_once_with("session")
        self.check_cleanup()

    async def test_parent_cancellation_after_child_completion(self):
        self.enter_stream.return_value = stream(
            turn("completed", "child"), turn("cancelled")
        )
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            await self.example.main()
        self.check_cleanup()

    async def test_expiry_after_completion(self):
        self.enter_stream.return_value = stream(
            turn("completed"), SimpleNamespace(type="agent.session.expired")
        )
        with self.assertRaisesRegex(RuntimeError, "session.expired"):
            await self.example.main()
        self.check_cleanup()


@unittest.skipUnless(os.getenv("RUN_LIVE_DOCKER") == "1", "requires paid API access")
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_end_to_end(self):
        self.assertEqual(await load_example().main(), 0)


if __name__ == "__main__":
    unittest.main()
