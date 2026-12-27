# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "openai>=3.72.0",
#     "blaxel>=0.4.30",
# ]
# ///

"""Run with uv run test_blaxel_lifecycle.py. Set RUN_LIVE_BLAXEL=1 for a paid run."""

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


def load_example():
    path = Path(__file__).with_name("main.py")
    spec = importlib.util.spec_from_file_location("blaxel_example", path)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", sys.path.copy()):
        previous = sys.modules.pop("sandbox", None)
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop("sandbox", None)
            if previous is not None:
                sys.modules["sandbox"] = previous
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
        box = AsyncMock()
        box.metadata.name = "sandbox"
        box.fs.read.return_value = "plan"
        self.read = box.fs.read
        provider = self.patch("SandboxInstance")
        self.create = provider.create = AsyncMock(return_value=box)
        self.cleanup = provider.delete = AsyncMock()
        self.patch("install_executor", AsyncMock())
        self.patch("start_executor", AsyncMock())

    async def test_session_suffix_is_safe_for_the_provider(self):
        self.sessions.create.return_value.id = "session_01AbC"
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        await self.example.main()
        name = self.create.call_args.args[0]["name"]
        self.assertRegex(name, r"^agents-api-[a-z0-9]+(-[a-z0-9]+)*$")
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session_01AbC")

    async def test_blank_plan_fails_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.read.return_value = "  \n"
        with self.assertRaisesRegex(RuntimeError, "did not write a migration plan"):
            await self.example.main()
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_complete_turn_reads_plan_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        await self.example.main()
        self.sessions.retrieve.assert_awaited_once_with("session")
        self.read.assert_awaited_once()
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_subagent_only_truncated_stream_rejects_partial_plan(self):
        self.events.__aiter__.return_value = [turn("completed", "child")]
        with self.assertRaisesRegex(RuntimeError, "without a completed turn"):
            await self.example.main()
        self.read.assert_not_called()
        self.cleanup.assert_awaited_once()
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
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_parent_failure_after_child_completion(self):
        self.events.__aiter__.return_value = [
            turn("completed", "child"),
            turn("failed"),
        ]
        with self.assertRaisesRegex(RuntimeError, "turn.failed"):
            await self.example.main()
        self.read.assert_not_called()
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session")


@unittest.skipUnless(
    os.getenv("RUN_LIVE_BLAXEL") == "1", "requires paid provider access"
)
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_end_to_end(self):
        # The example validates the generated plan and cleans up both resources.
        await load_example().main()


if __name__ == "__main__":
    unittest.main()
