# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "openai>=3.72.0",
#     "modal[api-proxy-support]>=1.7.0,<2",
# ]
# ///

"""Run with uv run test_modal_lifecycle.py. Set RUN_LIVE_MODAL=1 for a paid run."""

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


def load_example():
    path = Path(__file__).with_name("main.py")
    spec = importlib.util.spec_from_file_location("modal_example", path)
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
            patch.object(self.example, "start_modal_sandbox", return_value="sandbox")
        )
        self.enterContext(patch.object(self.example, "ensure_modal_sandbox_running"))
        self.stop = self.enterContext(patch.object(self.example, "stop_modal_sandbox"))

    def check_cleanup(self):
        self.stop.assert_awaited_once_with("sandbox")
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_successful_run(self):
        self.enter_stream.return_value = stream(
            turn("completed", "child"),
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        )
        self.assertEqual(await self.example.main(), 0)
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


@unittest.skipUnless(os.getenv("RUN_LIVE_MODAL") == "1", "requires paid API access")
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_end_to_end(self):
        self.assertEqual(await load_example().main(), 0)


if __name__ == "__main__":
    unittest.main()
