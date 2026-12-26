"""Run with Python 3.11+ using only the standard library."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from http.client import BadStatusLine, IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler

import trigger


class TriggerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(trigger, "TRIGGER_ID", ""))
        self.enterContext(patch.object(trigger, "ACCESS_TOKEN", ""))

    def credentials(self):
        trigger.TRIGGER_ID = "agtch_demo"
        trigger.ACCESS_TOKEN = "test-token"

    def test_preview_and_retry_keys(self):
        with patch("urllib.request.urlopen") as send:
            event = trigger.new_event()
            preview = trigger.handle_source_event(event)
            second = trigger.handle_source_event(trigger.new_event())
            self.assertFalse(preview["queued"])
            self.assertNotEqual(preview["idempotency_key"], second["idempotency_key"])
            self.assertEqual(trigger.handle_source_event(event), preview)
            send.assert_not_called()

    def test_post_acceptance_and_retry(self):
        event = trigger.new_event()
        request_data = trigger.build_backend_trigger_request(event)
        self.credentials()
        with patch("urllib.request.urlopen") as send:
            response = send.return_value.__enter__.return_value
            response.status = 202
            url = "https://chatgpt.com/c/example"
            response.read.return_value = json.dumps({"conversation_url": url}).encode()
            result = trigger.handle_source_event(event, live=True)
            self.assertIs(result["queued"], True)
            self.assertEqual(result["conversation_url"], url)
            request = send.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(json.loads(request.data), request_data["payload"])
            self.assertEqual(
                request.get_header("Idempotency-key"), request_data["idempotency_key"]
            )
            response.status = 200
            self.assertIsNone(trigger.handle_source_event(event, live=True)["queued"])

    def test_redirect_cannot_forward_token(self):
        self.credentials()
        with patch("urllib.request.urlopen") as send:
            send.return_value.__enter__.return_value.status = 204
            trigger.handle_source_event(trigger.new_event(), live=True)
        request = send.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        redirected = HTTPRedirectHandler().redirect_request(
            request, None, 302, "Found", {}, "https://example.org/"
        )
        self.assertFalse(redirected.has_header("Authorization"))

    def test_error_responses(self):
        event = trigger.new_event()
        self.credentials()
        for body in (
            b"[]",
            b'{"error":"bad"}',
            b"proxy failure",
            b'{"error":{"message":{"why":"denied"},"debug":"test-token"}}',
            b'{"error":{"message":"denied test-token","code":"bad","debug":"test-token"}}',
            b'{"error":{"message":"denied"}}',
        ):
            error = HTTPError(
                "https://example.invalid", 403, "Forbidden", {}, io.BytesIO(body)
            )
            with (
                self.subTest(body=body),
                patch("urllib.request.urlopen", side_effect=error),
            ):
                result = trigger.handle_source_event(event, live=True)
                self.assertIs(result["queued"], False)
                self.assertEqual(result["status"], 403)
                self.assertIsInstance(result["error"]["message"], str)
                self.assertNotIn("test-token", json.dumps(result))

    def test_timeout_preserves_the_retry_key(self):
        event = trigger.new_event()
        request_data = trigger.build_backend_trigger_request(event)
        self.credentials()
        with patch("urllib.request.urlopen") as send:
            send.side_effect = [TimeoutError("test-token"), send.return_value]
            response = send.return_value.__enter__.return_value
            response.status = 202
            response.read.return_value = b"{}"
            result = trigger.handle_source_event(event, live=True)
            retry = trigger.handle_source_event(event, live=True)
        first, second = (call.args[0] for call in send.call_args_list)
        self.assertEqual(first.data, second.data)
        for request in (first, second):
            self.assertEqual(
                request.get_header("Idempotency-key"), request_data["idempotency_key"]
            )
        self.assertIs(retry["queued"], True)
        self.assertIsNone(result["status"])
        self.assertIsNone(result["queued"])
        self.assertEqual(result["idempotency_key"], request_data["idempotency_key"])
        self.assertIn("unknown", result["error"]["message"])
        self.assertNotIn("test-token", json.dumps(result))

    def test_interrupted_http_responses(self):
        event = trigger.new_event()
        request_data = trigger.build_backend_trigger_request(event)
        self.credentials()

        class TruncatedBody(io.BytesIO):
            def read(self, *args):
                raise IncompleteRead(b"partial")

        for error, status in (
            (
                HTTPError("https://example.invalid", 503, "Busy", {}, TruncatedBody()),
                503,
            ),
            (BadStatusLine("malformed"), None),
        ):
            with (
                self.subTest(status=status),
                patch("urllib.request.urlopen", side_effect=error),
            ):
                result = trigger.handle_source_event(event, live=True)
                self.assertEqual(result["status"], status)
                self.assertIsNone(result["queued"])
                self.assertEqual(
                    result["idempotency_key"], request_data["idempotency_key"]
                )

    def test_lost_body_after_acceptance(self):
        event = trigger.new_event()
        self.credentials()
        with patch("urllib.request.urlopen") as send:
            response = send.return_value.__enter__.return_value
            response.status = 202
            response.read.side_effect = IncompleteRead(b"partial")
            result = trigger.handle_source_event(event, live=True)
        self.assertEqual(result["status"], 202)
        self.assertIs(result["queued"], True)
        self.assertNotIn("conversation_url", result)
        send.assert_called_once()

    def test_unusable_link_preserves_acceptance(self):
        event = trigger.new_event()
        self.credentials()
        for body in (
            b"invalid JSON",
            b"null",
            b'{"conversation_url": "https://chatgpt.com.example.invalid/c/demo"}',
            b'{"conversation_url": "https://chatgpt.com/c/test-token"}',
        ):
            with self.subTest(body=body), patch("urllib.request.urlopen") as send:
                response = send.return_value.__enter__.return_value
                response.status = 202
                response.read.return_value = body
                result = trigger.handle_source_event(event, live=True)
                self.assertIs(result["queued"], True)
                self.assertNotIn("conversation_url", result)

    def test_replay_file(self):
        with TemporaryDirectory() as d, patch("urllib.request.urlopen") as send:
            path = Path(d) / "event.json"
            with (
                patch.object(sys, "argv", ["trigger.py", "--save", str(path)]),
                redirect_stdout(io.StringIO()),
            ):
                trigger.main()
                with self.assertRaises(FileExistsError):
                    trigger.main()
            send.assert_not_called()
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.credentials()
            reply = send.return_value.__enter__.return_value
            reply.status = 202
            reply.read.return_value = b"{}"
            with (
                patch.object(
                    sys, "argv", ["trigger.py", "--live", "--event", str(path)]
                ),
                redirect_stdout(io.StringIO()),
            ):
                trigger.main()
            self.assertEqual(
                send.call_args.args[0].get_header("Idempotency-key"),
                trigger.build_backend_trigger_request(saved)["idempotency_key"],
            )

    def test_path_injection(self):
        with patch("urllib.request.urlopen") as send, self.assertRaises(ValueError):
            trigger.trigger_workspace_agent("agtch_a/../../other", "demo", {}, "key")
        send.assert_not_called()

    def test_missing_credentials(self):
        event = trigger.new_event()
        with patch("urllib.request.urlopen") as send:
            with self.assertRaisesRegex(RuntimeError, "WORKSPACE_AGENT_TRIGGER_ID"):
                trigger.handle_source_event(event, live=True)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
