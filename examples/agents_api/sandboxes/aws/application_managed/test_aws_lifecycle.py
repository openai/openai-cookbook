# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx2>=2.18.1", "openai>=3.72.0", "boto3>=1.44.22", "httpx[socks]>=0.29.0"]
# ///

"""Run with uv run test_aws_lifecycle.py.

For a paid run, configure the example as in the README and set RUN_LIVE_AWS=1.
"""

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2
from openai import AsyncOpenAI

MAIN = Path(__file__).with_name("main.py")


def load_example():
    spec = importlib.util.spec_from_file_location("aws_example", MAIN)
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
        directory = Path(self.enterContext(TemporaryDirectory()))
        image = directory / "image.json"
        image.write_text('{"region": "test", "image_arn": "image"}')
        execution = directory / "execution.json"
        execution.write_text("{}")
        self.args = SimpleNamespace(
            image_state=image,
            execution_state=execution,
            profile=None,
            output=directory / "result.txt",
            suspend_resume=False,
        )
        self.patch("boto3")
        self.patch("launch_microvm").return_value = {"microvmId": "vm"}
        self.output = self.patch("download_file")
        self.output.side_effect = lambda *args: self.args.output.write_text(
            self.example.GREETING
        )
        self.cleanup = self.patch("terminate_microvm")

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

    async def test_wrong_download_fails_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            completed(),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.output.side_effect = lambda *args: self.args.output.write_text("wrong")
        with self.assertRaisesRegex(RuntimeError, "did not match the expected text"):
            await self.example.main(self.args)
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
    os.getenv("RUN_LIVE_AWS") == "1", "requires paid API and provider access"
)
class LiveTests(unittest.TestCase):
    def test_end_to_end(self):
        with TemporaryDirectory() as output:
            subprocess.run(
                [
                    sys.executable,
                    str(MAIN),
                    "--output",
                    str(Path(output) / "hello.txt"),
                ],
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
