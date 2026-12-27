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
import re
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.github_issues import agent, github, main

REPORT_PATH = re.compile(r"/workspace/(investigation-[0-9a-f]{32}\.md)")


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
                self.assertRaises(
                    ValueError, github.clone_repository, url, Path("checkout")
                )
                run.assert_not_called()


class SampleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        client = self.enterContext(
            patch.object(agent, "AsyncOpenAI")
        ).return_value.__aenter__.return_value
        self.sessions = client.beta.agents.sessions
        self.session = SimpleNamespace(
            id="session",
            status="idle",
            required_actions=[],
            environment=SimpleNamespace(
                type="self_hosted",
                id="env",
                remote_url="https://example.invalid",
            ),
        )
        self.sessions.create = AsyncMock(return_value=self.session)
        self.sessions.retrieve = AsyncMock(return_value=self.session)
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

    def requested_report(self, workspace: Path) -> Path:
        instructions = self.sessions.create.await_args.kwargs["agent"]["instructions"]
        (filename,) = REPORT_PATH.findall(instructions)
        return workspace / filename

    async def test_waits_for_executor_before_submitting_once(self):
        pending = SimpleNamespace(
            status="requires_action",
            required_actions=[SimpleNamespace(type="environment_connection")],
        )
        self.sessions.retrieve.side_effect = [pending, self.session]
        with (
            patch.object(asyncio, "sleep") as sleep,
            self.assertRaisesRegex(RuntimeError, REPORT_PATH),
        ):
            await main.investigate_sample_issue()
        sleep.assert_awaited_once()
        self.sessions.stream.assert_called_once()

    async def test_cancellation_during_startup_removes_late_container(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()

        def launch(*args):
            loop.call_soon_threadsafe(started.set)
            self.assertTrue(release.wait(10))
            return self.executor.return_value

        self.executor.side_effect = launch
        task = asyncio.create_task(main.investigate_sample_issue())
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
            await asyncio.sleep(0)
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")
        self.sessions.stream.assert_not_called()
        self.assertFalse(self.executor.call_args.args[0].exists())

    async def test_cancellation_during_cleanup_finishes_session_delete(self):
        started = asyncio.Event()
        release = asyncio.Event()
        finished = asyncio.Event()

        async def delete(session_id):
            started.set()
            await release.wait()
            finished.set()

        self.sessions.delete.side_effect = delete
        task = asyncio.create_task(main.investigate_sample_issue())
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(finished.is_set())

    async def test_failed_session_never_receives_input(self):
        self.session.status = "failed"
        with self.assertRaisesRegex(RuntimeError, "failed"):
            await main.investigate_sample_issue()
        self.sessions.stream.assert_not_called()
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_executor_timeout_cleans_up_without_sending_input(self):
        self.session.status = "requires_action"
        self.session.required_actions = [SimpleNamespace(type="environment_connection")]
        with (
            patch.object(agent, "EXECUTOR_START_TIMEOUT", 0),
            self.assertRaisesRegex(TimeoutError, "executor"),
        ):
            await main.investigate_sample_issue()
        self.sessions.stream.assert_not_called()
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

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
            report = self.requested_report(workspace)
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

    async def test_missing_report_never_posts_repository_findings(self):
        def clone(url, workspace):
            workspace.mkdir()
            (workspace / "investigation.md").write_text("Old findings")

        event = {"issue": {"title": "Shipping"}, "repository": {"clone_url": "test"}}
        with (
            patch.object(main, "clone_repository", side_effect=clone),
            patch.object(main, "post_findings") as post,
            self.assertRaisesRegex(RuntimeError, REPORT_PATH),
        ):
            await main.handle_github_event(event)
        post.assert_not_awaited()
        self.assertFalse(self.executor.call_args.args[0].exists())
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_reruns_use_distinct_paths_even_for_identical_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            existing = workspace / "investigation.md"
            existing.write_bytes(b"Repository notes\r\n")
            reports = set()

            def launch(workspace, environment_id, remote_url):
                self.assertEqual(existing.read_bytes(), b"Repository notes\r\n")
                report = self.requested_report(workspace)
                self.assertFalse(report.exists())
                reports.add(report)
                report.write_text("Same findings")
                return self.executor.return_value

            self.executor.side_effect = launch
            issue = {"title": "Shipping", "body": "See /workspace/investigation.md"}
            for _ in range(2):
                result = await agent.investigate_issue(issue, workspace)
                report = self.requested_report(workspace)
                prompt = self.sessions.stream.call_args.kwargs["input"]
                self.assertEqual(REPORT_PATH.findall(prompt), [report.name])
                self.assertEqual(result["findings"], "Same findings")
            self.assertEqual(len(reports), 2)
            self.assertEqual(existing.read_bytes(), b"Repository notes\r\n")

    async def test_setup_failure_preserves_repository_file(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            existing = workspace / "investigation.md"
            existing.write_bytes(b"Prior findings\r\n")
            for error in (RuntimeError("setup failed"), asyncio.CancelledError()):
                self.sessions.create.side_effect = error
                with self.assertRaises(type(error)) as caught:
                    await agent.investigate_issue({"title": "Shipping"}, workspace)
                self.assertIs(caught.exception, error)
                self.assertEqual(existing.read_bytes(), b"Prior findings\r\n")
            self.executor.assert_not_called()

    def test_report_path_skips_existing_files_and_dangling_links(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            first, second, third = uuid4(), uuid4(), uuid4()
            existing = workspace / f"investigation-{first.hex}.md"
            existing.write_text("Prior report")
            link = workspace / f"investigation-{second.hex}.md"
            try:
                link.symlink_to("missing")
            except OSError as error:
                if getattr(error, "winerror", None) == 1314:
                    self.skipTest("Windows requires permission to create symlinks")
                raise
            with patch.object(agent, "uuid4", side_effect=[first, second, third]):
                report = agent.new_report_path(workspace)
            self.assertEqual(report, workspace / f"investigation-{third.hex}.md")
            self.assertTrue(link.is_symlink())
            self.assertEqual(existing.read_text(), "Prior report")

    async def test_linked_report_is_never_posted(self):
        def launch(workspace, environment_id, remote_url):
            (workspace.parent / "other.md").write_text("Other findings")
            try:
                self.requested_report(workspace).symlink_to("../other.md")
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
            self.assertRaisesRegex(RuntimeError, "regular file"),
        ):
            await main.handle_github_event(event)
        post.assert_not_awaited()
        self.assertFalse(self.executor.call_args.args[0].exists())
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    def test_rejects_hard_links_and_empty_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            prior = workspace / "investigation.md"
            prior.write_text("Prior findings")
            report = agent.new_report_path(workspace)
            report.hardlink_to(prior)
            with self.assertRaisesRegex(RuntimeError, "one link"):
                agent.read_report(report)
            empty = agent.new_report_path(workspace)
            empty.write_text(" \n")
            with self.assertRaisesRegex(RuntimeError, "empty"):
                agent.read_report(empty)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires named pipes")
    def test_report_must_be_a_regular_file(self):
        with tempfile.TemporaryDirectory() as directory:
            report = agent.new_report_path(Path(directory))
            os.mkfifo(report)
            with self.assertRaisesRegex(RuntimeError, "regular file"):
                agent.read_report(report)

    async def test_cancelled_investigation_never_prints_findings(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(type="agent.session.turn.cancelled")
        ]
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            await main.investigate_sample_issue()
        self.sessions.delete.assert_awaited_once_with("session")


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        secret = uuid4().hex
        self.enterContext(patch.dict(os.environ, GITHUB_WEBHOOK_SECRET=secret))
        self.clone = self.enterContext(patch.object(main, "clone_repository"))
        self.investigate = self.enterContext(patch.object(main, "investigate_issue"))
        self.investigate.return_value = {"findings": "Reproduced"}
        self.post = self.enterContext(patch.object(main, "post_findings"))
        self.body = (main.EXAMPLE_DIR / "sample_event.json").read_bytes()
        signature = hmac.digest(secret.encode(), self.body, "sha256").hex()
        self.headers = {
            "X-Hub-Signature-256": f"sha256={signature}",
            "X-GitHub-Delivery": uuid4().hex,
            "X-GitHub-Event": "issues",
        }

    async def deliver(self, app=main.app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
            response = await client.post(
                "https://example.invalid/webhooks/github",
                content=self.body,
                headers=self.headers,
            )
        response.raise_for_status()
        return response.json()["status"]

    async def test_failed_checkout_allows_retry(self):
        self.clone.side_effect = OSError("checkout failed")
        with self.assertRaisesRegex(OSError, "checkout failed"):
            await self.deliver()
        self.investigate.assert_not_awaited()
        self.clone.side_effect = None
        self.assertEqual(await self.deliver(), "accepted")
        self.post.assert_awaited_once()

    async def test_failed_investigation_allows_one_retry(self):
        self.investigate.side_effect = RuntimeError("session expired")
        with self.assertRaisesRegex(RuntimeError, "session expired"):
            await self.deliver()
        self.post.assert_not_awaited()

        self.investigate.side_effect = None
        results = await asyncio.gather(self.deliver(), self.deliver())
        self.assertCountEqual(results, ["accepted", "already_processed"])
        self.assertEqual(await self.deliver(), "already_processed")
        self.post.assert_awaited_once()

    async def test_failed_response_releases_queued_delivery(self):
        async def disconnect(scope, receive, send):
            async def fail_send(message):
                raise OSError("disconnected")

            await main.app(scope, receive, fail_send)

        with self.assertRaisesRegex(OSError, "disconnected"):
            await self.deliver(app=disconnect)
        self.clone.assert_not_called()
        self.assertEqual(await self.deliver(), "accepted")
        self.post.assert_awaited_once()

    async def test_cancelled_clone_holds_delivery_until_thread_finishes(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = threading.Event()

        def clone(url, workspace):
            loop.call_soon_threadsafe(started.set)
            self.assertTrue(release.wait(10))

        self.clone.side_effect = clone
        task = asyncio.create_task(self.deliver())
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
            await asyncio.sleep(0)
            self.assertEqual(await self.deliver(), "already_processed")
            self.assertTrue(self.clone.call_args.args[1].parent.is_dir())
            self.assertFalse(task.done())
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.investigate.assert_not_awaited()
        self.clone.side_effect = None
        self.assertEqual(await self.deliver(), "accepted")
        self.post.assert_awaited_once()

    async def test_cancelled_investigation_allows_retry(self):
        self.investigate.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.deliver()
        self.post.assert_not_awaited()
        self.investigate.side_effect = None
        self.assertEqual(await self.deliver(), "accepted")
        self.post.assert_awaited_once()

    async def test_uncertain_post_keeps_delivery(self):
        for error in (TimeoutError(), asyncio.CancelledError()):
            with self.subTest(error=error):
                self.headers["X-GitHub-Delivery"] = uuid4().hex
                self.post.side_effect = error
                with self.assertRaises(type(error)):
                    await self.deliver()
                self.assertEqual(await self.deliver(), "already_processed")
        self.assertEqual(self.post.await_count, 2)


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
