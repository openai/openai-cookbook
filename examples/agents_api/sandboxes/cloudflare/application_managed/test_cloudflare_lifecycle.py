# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=3.72.0", "httpx>=0.29.0"]
# ///

"""Run with uv run test_cloudflare_lifecycle.py. Set RUN_LIVE_CLOUDFLARE=1 for a paid run."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


def load_example():
    path = Path(__file__).with_name("main.py")
    spec = importlib.util.spec_from_file_location("cloudflare_example", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def turn(status, child=None):
    return SimpleNamespace(
        type=f"agent.session.turn.{status}", turn=SimpleNamespace(subagent_id=child)
    )


class RuntimeTests(unittest.TestCase):
    def test_sandbox_shim_matches_sdk(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
        version = manifest["dependencies"]["@cloudflare/sandbox"]
        dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn(
            f"COPY --from=docker.io/cloudflare/sandbox:{version} "
            "/usr/local/bin/sandbox-shim /usr/local/bin/sandbox-shim",
            dockerfile.splitlines(),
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
                    "CLOUDFLARE_SANDBOX_WORKER_URL": "https://worker.invalid",
                    "SANDBOX_CONTROL_TOKEN": "test",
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
        worker = self.patch("httpx").AsyncClient.return_value.__aenter__.return_value
        worker.post = AsyncMock(return_value=MagicMock())
        self.read = worker.get = AsyncMock(return_value=MagicMock(text="plan"))
        self.cleanup = worker.delete = AsyncMock(return_value=MagicMock())

    async def test_blank_plan_fails_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.read.return_value.text = "  \n"
        with self.assertRaisesRegex(RuntimeError, "did not write a migration plan"):
            await self.example.main()
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_waits_for_executor_then_reads_plan_and_cleans_up(self):
        self.sessions.retrieve.side_effect = [
            SimpleNamespace(
                status="requires_action",
                required_actions=[SimpleNamespace(type="environment_connection")],
            ),
            SimpleNamespace(status="idle"),
        ]
        self.events.__aiter__.return_value = [
            turn("completed"),
            SimpleNamespace(type="agent.session.idle"),
        ]
        with patch("asyncio.sleep") as sleep:
            await self.example.main()
        sleep.assert_awaited_once()
        self.sessions.stream.assert_called_once()
        self.read.assert_awaited_once()
        self.cleanup.assert_awaited_once()
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_unrelated_action_stops_before_input_and_cleans_up(self):
        self.sessions.retrieve.return_value = SimpleNamespace(
            status="requires_action",
            required_actions=[
                SimpleNamespace(type="environment_connection"),
                SimpleNamespace(type="approval"),
            ],
        )
        with self.assertRaisesRegex(RuntimeError, "requires_action"):
            await self.example.main()
        self.sessions.stream.assert_not_called()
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
    os.getenv("RUN_LIVE_CLOUDFLARE") == "1", "requires paid provider access"
)
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_end_to_end(self):
        # The example validates the generated plan and cleans up both resources.
        await load_example().main()


if __name__ == "__main__":
    unittest.main()
