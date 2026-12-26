# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai>=3.72.0",
#     "httpx>=0.29.0",
#     "docker>=7.2.0",
#     "fastapi>=0.167.0",
#     "python-dotenv>=1.2.4",
#     "uvicorn>=0.56.0",
# ]
# ///

"""Run offline with uv run test_github_issues.py from this directory.

For a paid run with the bundled sample, follow the README to build the
Docker image, export both API keys, and set RUN_LIVE_ISSUE=1.
"""

import asyncio
import hmac
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.github_issues import agent, github, main


class CloneRepositoryTests(unittest.TestCase):
    def test_clones_github_repository_with_scoped_credentials(self):
        url = "https://github.com/example-org/store_v2.py.git"
        workspace = Path("checkout")
        with (
            patch.dict(os.environ, {"GITHUB_TOKEN": "test-token"}),
            patch.object(github.subprocess, "run") as run,
        ):
            github.clone_repository(url, workspace)

        run.assert_called_once()
        self.assertEqual(
            run.call_args.args[0],
            ["git", "clone", "--depth", "1", "--", url, str(workspace)],
        )
        self.assertEqual(
            run.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
            "http.https://github.com/.extraheader",
        )

    def test_rejects_invalid_clone_urls_before_running_git(self):
        for url in (
            "--upload-pack=other",
            "file:///tmp/repo",
            "git@github.com:example/store.git",
            "http://github.com/example/store.git",
            "https://github.com.example.org/example/store.git",
            "https://github.com@example.org/example/store.git",
            "https://github.com/example/../store.git",
            "https://github.com/example/store.git\n",
            None,
        ):
            with self.subTest(url=url), patch.object(github.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    github.clone_repository(url, Path("checkout"))
                run.assert_not_called()


class SampleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        client = self.enterContext(
            patch.object(agent, "AsyncOpenAI")
        ).return_value.__aenter__.return_value
        self.sessions = client.beta.agents.sessions
        self.session = SimpleNamespace(
            id="session",
            environment=SimpleNamespace(
                type="self_hosted",
                id="env",
                remote_url="https://example.invalid",
            ),
        )
        self.sessions.create = AsyncMock(return_value=self.session)
        self.sessions.delete = AsyncMock()
        self.sessions.stream = MagicMock()
        self.events = self.sessions.stream.return_value.__aenter__.return_value
        self.executor = self.enterContext(patch.object(agent, "start_executor"))
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="Checked"
            ),
            SimpleNamespace(type="agent.session.idle"),
        ]

    async def test_expiry_after_partial_output_fails_and_cleans_up(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="partial"
            ),
            SimpleNamespace(type="agent.session.expired"),
        ]
        with self.assertRaisesRegex(RuntimeError, "session expired"):
            await main.investigate_sample_issue()
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_sample_issue_prints_findings_and_removes_workspace(self):
        def launch(workspace, environment_id, remote_url):
            self.assertTrue(any(workspace.iterdir()))
            report = workspace / "investigation.md"
            report.write_text("In progress")
            container.remove.side_effect = lambda force: report.write_text(
                "Reproduced the issue"
            )
            return container

        container = MagicMock()
        self.executor.side_effect = launch
        with redirect_stdout(io.StringIO()) as stdout:
            await main.investigate_sample_issue()
        self.assertIn("Reproduced the issue", stdout.getvalue())
        self.assertFalse(self.executor.call_args.args[0].exists())
        container.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_missing_report_cleans_up_and_fails(self):
        with self.assertRaisesRegex(RuntimeError, "investigation.md"):
            await main.investigate_sample_issue()
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_linked_report_is_never_posted(self):
        def launch(workspace, environment_id, remote_url):
            (workspace.parent / "other.md").write_text("Other findings")
            try:
                (workspace / "investigation.md").symlink_to("../other.md")
            except OSError as error:
                if getattr(error, "winerror", None) == 1314:
                    self.skipTest("Windows requires permission to create symlinks")
                raise
            return self.executor.return_value

        self.executor.side_effect = launch
        event = {"issue": {"title": "Shipping"}, "repository": {"clone_url": "test"}}
        with (
            patch.object(
                main, "clone_repository", side_effect=lambda url, path: path.mkdir()
            ),
            patch.object(main, "post_findings") as post,
            self.assertRaisesRegex(RuntimeError, "investigation.md"),
        ):
            await main.handle_github_event(event)
        post.assert_not_awaited()
        self.assertFalse(self.executor.call_args.args[0].exists())
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires named pipes")
    def test_report_must_be_a_regular_file(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            os.mkfifo(workspace / "investigation.md")
            with self.assertRaisesRegex(RuntimeError, "investigation.md"):
                agent.read_report(workspace)

    async def test_cancelled_investigation_never_prints_findings(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(type="agent.session.turn.cancelled")
        ]
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            await main.investigate_sample_issue()
        self.sessions.delete.assert_awaited_once_with("session")


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(main, "DELIVERIES", set()))
        secret = "test"
        self.enterContext(patch.dict(os.environ, GITHUB_WEBHOOK_SECRET=secret))
        self.enterContext(patch.object(main, "clone_repository"))
        self.investigate = self.enterContext(patch.object(main, "investigate_issue"))
        self.investigate.return_value = {"findings": "Reproduced"}
        self.post = self.enterContext(patch.object(main, "post_findings"))
        body = (main.EXAMPLE_DIR / "sample_event.json").read_bytes()
        signature = hmac.digest(secret.encode(), body, "sha256").hex()
        self.request = AsyncMock(spec=main.Request)
        self.request.body.return_value = body
        self.request.headers = {
            "x-hub-signature-256": f"sha256={signature}",
            "x-github-delivery": "delivery-1",
            "x-github-event": "issues",
        }

    async def deliver(self, expected):
        tasks = main.BackgroundTasks()
        response = await main.github_webhook(self.request, tasks)
        self.assertEqual(response["status"], expected)
        if expected == "already_processed":
            self.assertFalse(tasks.tasks)
        return tasks

    async def test_redelivery_after_failed_investigation(self):
        tasks = await self.deliver("accepted")
        await self.deliver("already_processed")
        self.investigate.side_effect = RuntimeError("session expired")
        with self.assertRaisesRegex(RuntimeError, "session expired"):
            await tasks()
        self.post.assert_not_awaited()

        self.investigate.side_effect = None
        retry = await self.deliver("accepted")
        await retry()
        self.post.assert_awaited_once()
        await self.deliver("already_processed")

    async def test_cancelled_investigation_allows_redelivery(self):
        self.investigate.side_effect = asyncio.CancelledError()
        tasks = await self.deliver("accepted")
        with self.assertRaises(asyncio.CancelledError):
            await tasks()
        await self.deliver("accepted")

    async def test_uncertain_comment_outcome_keeps_delivery_id(self):
        self.post.side_effect = TimeoutError()
        tasks = await self.deliver("accepted")
        with self.assertRaises(TimeoutError):
            await tasks()
        await self.deliver("already_processed")


@unittest.skipUnless(
    os.getenv("RUN_LIVE_ISSUE") == "1", "requires Docker and paid API access"
)
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_bundled_issue(self):
        with redirect_stdout(io.StringIO()) as stdout:
            await main.investigate_sample_issue()
        self.assertTrue(stdout.getvalue().strip())


if __name__ == "__main__":
    unittest.main()
