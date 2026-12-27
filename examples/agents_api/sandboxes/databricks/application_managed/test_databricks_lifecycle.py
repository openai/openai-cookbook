# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx2>=2.18.1", "openai>=3.72.0", "databricks-sdk>=0.175.0"]
# ///

"""Run with uv run test_databricks_lifecycle.py.

For a paid run, configure the example as in the README and set RUN_LIVE_DATABRICKS=1.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
from openai import AsyncOpenAI

MAIN = Path(__file__).with_name("main.py")


def load_example():
    spec = importlib.util.spec_from_file_location("databricks_example", MAIN)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", sys.path.copy()):
        previous = sys.modules.pop("common", None)
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop("common", None)
            if previous is not None:
                sys.modules["common"] = previous
    return module


def completed(child=None):
    return SimpleNamespace(
        type="agent.session.turn.completed",
        turn=SimpleNamespace(id="turn", subagent_id=child),
    )


class ProvisioningTests(unittest.TestCase):
    def test_delete_only_new_sandbox_on_startup_failure(self):
        from databricks.sdk.errors import NotFound

        example = load_example()
        for create, keep in [(True, False), (True, True), (False, False)]:
            with self.subTest(create=create, keep=keep):
                workspace = MagicMock()
                api = workspace.sandbox
                errors = [NotFound("missing")] if create else [MagicMock()]
                api.get_sandbox.side_effect = [*errors, TimeoutError("startup")]
                with self.assertRaisesRegex(TimeoutError, "startup"):
                    example.provision_sandbox(workspace, "example", keep_sandbox=keep)
                if create and not keep:
                    api.delete_sandbox.assert_called_once_with("sandboxes/example")
                else:
                    api.delete_sandbox.assert_not_called()


class CleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_busy_session_is_cancelled_and_deletion_confirmed(self):
        example = load_example()
        requests = []
        responses = iter([409, 202, 200, 404])

        def respond(request):
            requests.append(request)
            return httpx2.Response(next(responses), json={})

        async with AsyncOpenAI(
            api_key="test",
            base_url="https://example.invalid/v1",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        ) as client:
            with patch("asyncio.sleep", new_callable=AsyncMock):
                await example.delete_session(client, "session")
        self.assertEqual(
            [r.method for r in requests], ["DELETE", "POST", "DELETE", "GET"]
        )
        self.assertTrue(requests[1].url.path.endswith("/session/events"))
        self.assertEqual(
            json.loads(requests[1].content)["events"],
            [{"type": "agent.session.input.cancel"}],
        )


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def patch(self, name):
        return self.enterContext(patch.object(self.example, name))

    def setUp(self):
        self.example = load_example()
        client = self.patch("AsyncOpenAI").return_value.__aenter__.return_value
        self.sessions = client.beta.agents.sessions
        self.sessions.create = AsyncMock(
            return_value=SimpleNamespace(
                id="session",
                environment=SimpleNamespace(
                    id="env", remote_url="https://example.invalid"
                ),
            )
        )
        self.sessions.retrieve = AsyncMock(return_value=SimpleNamespace(status="idle"))
        self.sessions.stream = MagicMock()
        self.events = self.sessions.stream.return_value.__aenter__.return_value
        self.delete = self.patch("delete_session")
        self.args = SimpleNamespace(
            executor_api_key="test",
            profile=None,
            model="gpt-6.2-sol",
            sandbox_id="sandbox",
            inactivity_timeout=900,
            keep_sandbox=False,
        )
        self.patch("WorkspaceClient")
        self.patch("provision_sandbox").return_value = "sandbox"
        self.patch("prepare_workspace")
        self.patch("start_executor").return_value = 123
        self.patch("confirm_executor")
        self.output = self.patch("verify_output")
        self.patch("stop_executor")
        self.cleanup = self.patch("delete_sandbox")

    def check_cleanup(self):
        self.cleanup.assert_called_once()
        self.delete.assert_awaited_once()

    async def test_complete_turn_checks_output(self):
        self.events.__aiter__.return_value = [
            completed("child"),
            completed(),
            SimpleNamespace(type="agent.session.idle"),
        ]
        await self.example.main(self.args)
        self.sessions.retrieve.assert_awaited_once_with("session")
        self.output.assert_called_once()
        self.check_cleanup()

    async def test_child_alone_cannot_complete_task(self):
        self.events.__aiter__.return_value = [completed("child")]
        with self.assertRaisesRegex(RuntimeError, "without a completed turn"):
            await self.example.main(self.args)
        self.output.assert_not_called()
        self.check_cleanup()

    async def test_failure_after_completed_turn_skips_output(self):
        self.events.__aiter__.return_value = [
            completed(),
            SimpleNamespace(type="agent.session.failed"),
        ]
        with self.assertRaisesRegex(RuntimeError, "session.failed"):
            await self.example.main(self.args)
        self.output.assert_not_called()
        self.check_cleanup()

    async def test_expiry_after_completed_turn_skips_output(self):
        self.events.__aiter__.return_value = [
            completed(),
            SimpleNamespace(type="agent.session.expired"),
        ]
        with self.assertRaisesRegex(RuntimeError, "session.expired"):
            await self.example.main(self.args)
        self.output.assert_not_called()
        self.check_cleanup()


@unittest.skipUnless(
    os.getenv("RUN_LIVE_DATABRICKS") == "1", "requires paid API and provider access"
)
class LiveTests(unittest.TestCase):
    def test_end_to_end(self):
        from uuid import uuid4

        subprocess.run(
            [sys.executable, str(MAIN), "--sandbox-id", f"test-{uuid4().hex[:12]}"],
            check=True,
        )


if __name__ == "__main__":
    unittest.main()
