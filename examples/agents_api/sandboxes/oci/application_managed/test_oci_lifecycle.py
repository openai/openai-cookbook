# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=3.72.0"]
# ///

"""Run with uv run test_oci_lifecycle.py.

For a paid run, set RUN_LIVE_OCI=1 and pass --with "$OCI_SANDBOX_SDK_WHEEL"
as in the README.
"""

import importlib.util
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


def load_example():
    path = Path(__file__).with_name("main.py")
    spec = importlib.util.spec_from_file_location("oci_example", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def turn(status, child=None):
    return SimpleNamespace(
        type=f"agent.session.turn.{status}", turn=SimpleNamespace(subagent_id=child)
    )


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def patch(self, name, value=None):
        return self.enterContext(
            patch.object(
                self.example, name, value if value is not None else MagicMock()
            )
        )

    def setUp(self):
        self.example = load_example()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "OCI_SANDBOX_PROJECT_ID": "test",
                    "OPENAI_API_KEY": "test",
                    "OPENAI_EXECUTOR_API_KEY": "test",
                },
            )
        )
        client = self.patch("AsyncOpenAI").return_value.__aenter__.return_value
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
        self.events = self.sessions.stream.return_value.__aenter__.return_value
        self.patch("build_sandbox_client")
        self.patch("create_sandbox", MagicMock(return_value="sandbox"))
        for name in (
            "wait_for_sandbox_state",
            "install_executor",
            "write_brief",
            "start_executor",
        ):
            self.patch(name)
        self.read = self.patch("read_text_file", MagicMock(return_value="plan"))
        self.cleanup = self.patch("stop_and_delete_sandbox")

    async def test_blank_plan_fails_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.read.return_value = "  \n"
        with self.assertRaisesRegex(RuntimeError, "did not write a migration plan"):
            await self.example.main()
        self.cleanup.assert_called_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_complete_turn_reads_plan_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        await self.example.main()
        self.sessions.retrieve.assert_awaited_once_with("session")
        self.read.assert_called_once()
        self.cleanup.assert_called_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_subagent_only_truncated_stream_rejects_partial_plan(self):
        self.events.__aiter__.return_value = [turn("completed", "child")]
        with self.assertRaisesRegex(RuntimeError, "without a completed turn"):
            await self.example.main()
        self.read.assert_not_called()
        self.cleanup.assert_called_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_session_deleted_even_when_provider_cleanup_fails(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.cleanup.side_effect = RuntimeError("cleanup failed")
        with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
            await self.example.main()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_session_failure_after_completed_turn(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.failed"),
        ]
        with self.assertRaisesRegex(RuntimeError, "session.failed"):
            await self.example.main()
        self.read.assert_not_called()
        self.cleanup.assert_called_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_parent_failure_after_child_completion(self):
        self.events.__aiter__.return_value = [
            turn("completed", "child"),
            turn("failed"),
        ]
        with self.assertRaisesRegex(RuntimeError, "turn.failed"):
            await self.example.main()
        self.read.assert_not_called()
        self.cleanup.assert_called_once()
        self.sessions.delete.assert_awaited_once_with("session")


@unittest.skipUnless(os.getenv("RUN_LIVE_OCI") == "1", "requires paid provider access")
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_end_to_end(self):
        # The example validates the generated plan and cleans up both resources.
        await load_example().main()


if __name__ == "__main__":
    unittest.main()
