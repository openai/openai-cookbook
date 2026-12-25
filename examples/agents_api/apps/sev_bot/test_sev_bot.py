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

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.sev_bot import agent, main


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
        self.payload = {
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
        for headers in ({}, {"Authorization": b"Bearer \xff"}):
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


if __name__ == "__main__":
    unittest.main()
