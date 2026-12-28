# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai>=3.72.0",
#     "aiohttp>=3.14.5",
#     "docker>=7.2.0",
#     "fastapi>=0.167.0",
#     "python-dotenv>=1.2.4",
#     "slack-sdk>=3.50.0",
#     "uvicorn>=0.56.0",
# ]
# ///

"""Run offline with uv run test_sev_bot.py from this directory."""

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.sev_bot import agent, alerts, main


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"ALERT_WEBHOOK_TOKEN": "local-test"}))
        client = MagicMock()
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
        self.sessions.retrieve = AsyncMock(return_value=SimpleNamespace(status="idle"))
        self.sessions.delete = AsyncMock()
        self.sessions.stream = MagicMock()
        self.events = self.sessions.stream.return_value.__aenter__.return_value
        self.executor = self.enterContext(patch.object(agent, "start_executor"))
        self.slack = AsyncMock()
        self.slack.post.return_value = {"ts": "1.0"}
        self.bot = agent.IncidentBot(client, slack=self.slack, history=[])
        self.enterContext(patch.object(main.app.state, "bot", self.bot, create=True))
        # Supply the test bot directly so startup needs no Slack or OpenAI credentials.
        self.http = TestClient(main.app)
        self.addCleanup(self.http.close)
        self.payload: dict[str, list[dict[str, Any]]] = {
            "alerts": [
                {
                    "fingerprint": "checkout",
                    "labels": {
                        "service": "checkout-api",
                        "severity": "critical",
                    },
                }
            ]
        }

    def send(self, token=None):
        if token is None:
            token = os.environ["ALERT_WEBHOOK_TOKEN"]
        return self.http.post(
            "/webhooks/alerts",
            json=self.payload,
            headers={"Authorization": f"Bearer {token}"},
        )

    def test_alert_through_investigation_and_duplicate(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="Investigated"
            ),
            SimpleNamespace(type="agent.session.idle"),
        ]
        response = self.send()
        self.assertEqual(response.status_code, 200)
        incident = self.bot.incident(response.json()["incidents"][0])
        self.assertEqual(incident.status, "investigated")
        self.assertEqual(incident.analysis, "Investigated")
        self.assertIn("Investigated", self.slack.post.call_args.args[0])
        self.assertEqual(self.send().json()["status"], "already_tracking")
        self.sessions.create.assert_awaited_once()
        self.sessions.retrieve.assert_awaited_once_with("session")
        self.executor.assert_called_once()

    def test_alerts_require_a_configured_token(self):
        for token in (None, "", "   "):
            with self.subTest(token=token):
                if token is None:
                    os.environ.pop("ALERT_WEBHOOK_TOKEN", None)
                else:
                    os.environ["ALERT_WEBHOOK_TOKEN"] = token
                response = self.http.post("/webhooks/alerts", json=self.payload)
                self.assertEqual(response.status_code, 500)
                self.assertEqual(self.send(str(token)).status_code, 500)
        self.assertFalse(self.bot.incidents)
        self.sessions.create.assert_not_called()
        self.executor.assert_not_called()
        self.slack.post.assert_not_called()

    def test_invalid_token_never_starts_a_session(self):
        self.assertEqual(self.send("wrong").status_code, 401)
        for headers in ({}, {b"Authorization": b"Bearer \xff"}):
            with self.subTest(headers=headers):
                response = self.http.post(
                    "/webhooks/alerts", content=b"invalid JSON", headers=headers
                )
                self.assertEqual(response.status_code, 401)
        self.assertFalse(self.bot.incidents)
        self.sessions.create.assert_not_called()
        self.executor.assert_not_called()
        self.slack.post.assert_not_called()

    def test_unknown_service_does_not_launch_sandbox(self):
        self.payload["alerts"][0]["labels"]["service"] = "unknown"
        self.assertEqual(self.send().status_code, 400)
        self.executor.assert_not_called()

    def test_rejected_batch_can_be_corrected_and_retried(self):
        first = self.payload["alerts"][0]
        second = {**first, "fingerprint": "second"}
        unknown = {**second, "labels": {"service": "unknown"}}
        number = self.bot.next_incident_number
        for batch in ([unknown, first], [first, unknown]):
            with self.subTest(batch=batch):
                self.payload["alerts"] = batch
                response = self.send()
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["detail"], "Unknown service: unknown")
                self.assertFalse(self.bot.incidents)
                self.assertFalse(self.bot.fingerprints)
                self.assertEqual(self.bot.next_incident_number, number)
                self.sessions.create.assert_not_called()
                self.slack.post.assert_not_called()
                self.executor.assert_not_called()

        self.payload["alerts"] = [first, second]
        self.assertEqual(
            self.send().json(),
            {
                "status": "accepted",
                "incidents": [f"INC-{number}", f"INC-{number + 1}"],
            },
        )
        self.assertEqual(self.send().json()["status"], "already_tracking")
        self.assertEqual(self.sessions.create.await_count, 2)

    def test_rejection_preserves_failed_incident_for_one_retry(self):
        first = self.payload["alerts"][0]
        incident = self.bot.start_incident(first)
        incident.status = "failed"
        unknown = {"fingerprint": "other", "labels": {"service": "unknown"}}
        self.payload["alerts"] = [first, unknown]
        self.assertEqual(self.send().status_code, 400)
        self.assertEqual(incident.status, "failed")
        self.assertEqual(list(self.bot.incidents), [incident.id])
        self.sessions.create.assert_not_called()

        self.payload["alerts"] = [first, first]
        self.assertEqual(
            self.send().json(), {"status": "accepted", "incidents": [incident.id]}
        )
        self.assertEqual(incident.status, "investigated")
        self.sessions.create.assert_awaited_once()

    def test_rejection_does_not_schedule_partial_work(self):
        first = self.payload["alerts"][0]
        incident = self.bot.start_incident(first)
        batch = [
            {**first, "status": "resolved"},
            {**first, "fingerprint": "second"},
            {"fingerprint": "other", "labels": {"service": "unknown"}},
        ]
        tasks = BackgroundTasks()
        tasks.add_task(AsyncMock())
        original = list(tasks.tasks)
        with self.assertRaises(HTTPException) as error:
            alerts.queue_alerts(self.bot, {"alerts": batch}, tasks)
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(tasks.tasks, original)
        self.assertEqual(list(self.bot.incidents), [incident.id])

    def test_malformed_alert_does_not_strand_an_earlier_firing(self):
        first = self.payload["alerts"][0]
        for field in ("labels", "annotations"):
            for invalid in (None, []):
                with self.subTest(field=field, invalid=invalid):
                    self.payload["alerts"] = [
                        first,
                        {**first, "fingerprint": "other", field: invalid},
                    ]
                    self.assertEqual(self.send().status_code, 400)
                    self.assertFalse(self.bot.incidents)
                    self.assertFalse(self.bot.fingerprints)
                    self.sessions.create.assert_not_called()

    def test_invalid_labels_cannot_supply_a_fallback_fingerprint(self):
        self.payload["alerts"].append({"labels": None})
        self.assertEqual(self.send().status_code, 400)
        self.assertFalse(self.bot.incidents)
        self.sessions.create.assert_not_called()

    def test_duplicates_and_resolutions_skip_service_lookup(self):
        first = self.payload["alerts"][0]
        duplicate = {**first, "labels": {"service": "unknown"}}
        resolved = {**duplicate, "status": "resolved", "annotations": None}
        self.payload["alerts"] = [resolved, first, duplicate]
        result = self.send().json()
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(len(result["incidents"]), 1)
        self.payload["alerts"] = [{**duplicate, "labels": None}]
        self.assertEqual(self.send().json()["status"], "already_tracking")
        self.sessions.create.assert_awaited_once()

        self.payload["alerts"] = [resolved]
        with patch.object(agent, "save_history"):
            self.assertEqual(self.send().json(), result)
        self.assertFalse(self.bot.fingerprints)
        self.assertEqual(self.send().json(), {"status": "ignored", "incidents": []})

    def test_expired_session_drops_partial_investigation(self):
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="partial"
            ),
            SimpleNamespace(type="agent.session.expired"),
        ]
        with self.assertLogs("examples.agents_api.apps.sev_bot.alerts", level="ERROR"):
            response = self.send()
        incident = self.bot.incident(response.json()["incidents"][0])
        self.assertEqual(incident.status, "failed")
        self.slack.post.assert_awaited_once()
        self.assertNotIn("partial", self.slack.post.call_args.args[0])
        self.sessions.delete.assert_awaited_once_with("session")
        self.executor.return_value.remove.assert_called_once_with(force=True)


class RollbackTests(unittest.IsolatedAsyncioTestCase):
    retry: BackgroundTasks

    def setUp(self):
        client = AsyncMock()
        self.sessions = client.beta.agents.sessions
        self.slack = AsyncMock()
        self.slack.post.return_value = {"ts": "1.0"}
        self.history = Path(self.enterContext(TemporaryDirectory())) / "history.json"
        self.bot = agent.IncidentBot(
            client, slack=self.slack, history=[], history_path=self.history
        )
        self.alert = {"fingerprint": "retry", "labels": {"service": "checkout-api"}}
        self.incident = self.bot.start_incident(self.alert)
        self.incident.session_id = "old"
        self.call = SimpleNamespace(
            type="function_call",
            name="propose_rollback",
            turn_id="turn",
            call_id="call",
            arguments={
                "service": "checkout-api",
                "version": "2026.08.26.3",
                "reason": "regression",
            },
        )
        self.sessions.retrieve.return_value = SimpleNamespace(
            id="old", required_actions=[self.call]
        )
        self.enterContext(patch.object(main.app.state, "bot", self.bot, create=True))
        self.enterContext(patch.object(main, "verify_slack_request"))
        self.http = TestClient(main.app)
        self.addCleanup(self.http.close)

    def assert_action_status(self, expected):
        if self.incident.action is None:
            self.fail("Expected a rollback proposal.")
        self.assertEqual(self.incident.action["status"], expected)

    def approval_button(self):
        for post in reversed(self.slack.post.call_args_list):
            if blocks := post.kwargs.get("blocks"):
                return blocks[1]["elements"][0]
        self.fail("No approval posted")

    def click(self, button):
        payload = json.dumps({"actions": [button]})
        return self.http.post("/slack/actions", data={"payload": payload}).status_code

    async def fail_stream(self):
        with patch.object(
            self.bot, "_investigate", side_effect=RuntimeError("stream failed")
        ):
            with self.assertRaisesRegex(RuntimeError, "stream failed"):
                await self.bot.investigate(self.incident)

    def queue_retry(self):
        tasks = BackgroundTasks()
        reply = alerts.queue_alerts(self.bot, {"alerts": [self.alert]}, tasks)
        self.assertEqual(reply["status"], "accepted")
        return tasks

    def prepare_replacement(self):
        session = SimpleNamespace(
            id="new",
            status="idle",
            required_actions=[self.call],
            environment=SimpleNamespace(
                type="self_hosted", id="env", remote_url="https://example.invalid"
            ),
        )
        self.sessions.create.return_value = session
        self.sessions.retrieve.return_value = session
        self.enterContext(patch.object(agent, "start_executor"))

        async def events():
            await self.bot.request_approval("new")
            yield SimpleNamespace(type="agent.session.idle")

        self.sessions.stream = MagicMock()
        self.sessions.stream.return_value.__aenter__.return_value = events()

    async def test_approved_rollback_survives_stream_failure_and_resolution(self):
        await self.bot.request_approval("old")
        await self.bot.decide_rollback(self.incident.id, True, "call")
        await self.fail_stream()
        await self.bot.resolve(self.incident.id)
        saved = json.loads(self.history.read_text())
        self.assertEqual(
            saved[0]["resolution"],
            "Rollback to 2026.08.26.3 was approved; execution was not recorded.",
        )

    async def test_in_flight_rejection_cannot_overwrite_failure(self):
        submitting = asyncio.Event()
        finish = asyncio.Event()

        async def submit(*args, **kwargs):
            submitting.set()
            await finish.wait()

        await self.bot.request_approval("old")
        self.sessions.events.create.side_effect = submit
        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            tasks.create_task(self.bot.decide_rollback(self.incident.id, False, "call"))
            await submitting.wait()
            tasks.create_task(self.fail_stream())
            await asyncio.sleep(0)
            finish.set()
        self.assertEqual(self.incident.status, "failed")
        self.assert_action_status("rejected")
        self.prepare_replacement()
        retry = self.queue_retry()
        await retry()
        self.assertFalse(
            self.sessions.events.create.call_args.kwargs["events"][0]["success"]
        )
        self.assert_action_status("rejected")

    async def test_malformed_slack_approval_never_submits(self):
        await self.bot.request_approval("old")
        button = self.approval_button()
        approval = json.loads(button["value"])
        for field in ("incident_id", "call_id", "proposal_id"):
            for invalid in (None, 42, [], " "):
                with self.subTest(field=field, invalid=invalid):
                    value = json.dumps({**approval, field: invalid})
                    self.assertEqual(self.click({**button, "value": value}), 400)
        self.sessions.events.create.assert_not_awaited()

    async def test_retry_during_delete_ignores_old_webhook_and_buttons(self):
        await self.bot.request_approval("old")
        old_button = self.approval_button()

        async def delete(session_id):
            self.retry = self.queue_retry()
            await self.bot.request_approval(session_id)

        self.sessions.delete.side_effect = delete
        await self.fail_stream()
        self.slack.post.assert_awaited_once()
        self.assertIsNone(self.incident.action)
        self.assertIsNone(self.incident.slack_approval_ts)

        # Deliberately reuse both the call and turn IDs in a different session.
        self.prepare_replacement()
        await self.retry()
        self.assertEqual(self.incident.status, "awaiting_approval")
        new_button = self.approval_button()
        with self.assertLogs(agent.logger, level="ERROR"):
            self.assertEqual(self.click(old_button), 200)
        self.sessions.events.create.assert_not_awaited()
        self.assertEqual(self.click(new_button), 200)
        self.sessions.events.create.assert_awaited_once()
        self.assert_action_status("approved")

    async def test_follow_up_retries_deletion_before_replacing_session(self):
        await self.bot.request_approval("old")
        self.sessions.delete.side_effect = [OSError("offline"), None]
        await self.fail_stream()
        self.assertIsNone(self.incident.session_id)
        self.prepare_replacement()
        await self.bot.investigate(self.incident, "Try again")
        self.assertEqual(self.sessions.delete.await_count, 2)
        self.assertEqual(self.incident.session_id, "new")
        self.assertEqual(self.incident.status, "awaiting_approval")

    async def test_refire_during_resolution_post_starts_a_new_incident(self):
        self.incident.slack_thread_ts = "1.0"
        self.bot.slack_threads["1.0"] = self.incident.id

        async def refire(*args, **kwargs):
            self.assertEqual(self.incident.status, "resolved")
            self.assertNotIn("1.0", self.bot.slack_threads)
            self.retry = self.queue_retry()
            return {"ts": "2.0"}

        self.slack.post.side_effect = refire
        await self.bot.resolve(self.incident.id)
        replacement = self.bot.incident(
            self.bot.fingerprints[self.incident.fingerprint]
        )
        self.assertNotEqual(replacement.id, self.incident.id)
        with patch.object(self.bot, "_investigate") as investigate:
            await self.retry()
        investigate.assert_awaited_once_with(replacement, None)

    async def test_failed_history_write_releases_pending_request(self):
        await self.bot.request_approval("old")
        with patch.object(agent, "save_history", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                await self.bot.resolve(self.incident.id)
        self.assertIsNone(self.incident.action)
        self.assertEqual(
            self.bot.fingerprints[self.incident.fingerprint], self.incident.id
        )
        self.prepare_replacement()
        retry = self.queue_retry()
        await retry()
        self.assertEqual(self.incident.status, "awaiting_approval")


if __name__ == "__main__":
    unittest.main()
