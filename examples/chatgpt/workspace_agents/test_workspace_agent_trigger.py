"""Run with Python 3.11+ using only the standard library."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from http.client import BadStatusLine, IncompleteRead
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

NOTEBOOK = Path(__file__).with_name("workspace-agents-api-trigger.ipynb")


def run_example():
    scope = {}
    with patch.dict(os.environ, {}, clear=True), redirect_stdout(io.StringIO()):
        for cell in json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]:
            if cell["cell_type"] == "code":
                # Execute only code from the checked-in notebook.
                exec("".join(cell["source"]), scope)  # noqa: S102
    return scope


class TriggerTests(unittest.TestCase):
    def test_preview_and_retry_keys(self):
        with patch("urllib.request.urlopen") as send:
            first = run_example()
            second = run_example()
            preview = first["backend_preview"]
            self.assertFalse(preview["queued"])
            self.assertNotEqual(preview["idempotency_key"], second["idempotency_key"])
            self.assertEqual(
                first["handle_source_event"](first["source_event"]), preview
            )
            send.assert_not_called()

    def test_post_acceptance_and_retry(self):
        scope = run_example()
        scope.update(TRIGGER_ID="agtch_demo", ACCESS_TOKEN="test-token")
        with patch("urllib.request.urlopen") as send:
            response = send.return_value.__enter__.return_value
            response.status = 202
            url = "https://chatgpt.com/c/example"
            response.read.return_value = json.dumps({"conversation_url": url}).encode()
            result = scope["handle_source_event"](scope["source_event"], live=True)
            self.assertIs(result["queued"], True)
            self.assertEqual(result["conversation_url"], url)
            request = send.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(json.loads(request.data), scope["payload"])
            self.assertEqual(
                request.get_header("Idempotency-key"), scope["idempotency_key"]
            )
            response.status = 200
            self.assertIsNone(
                scope["handle_source_event"](scope["source_event"], live=True)["queued"]
            )

    def test_error_responses(self):
        scope = run_example()
        scope.update(TRIGGER_ID="agtch_demo", ACCESS_TOKEN="test-token")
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
                result = scope["handle_source_event"](scope["source_event"], live=True)
                self.assertIs(result["queued"], False)
                self.assertEqual(result["status"], 403)
                self.assertIsInstance(result["error"]["message"], str)
                self.assertNotIn("test-token", json.dumps(result))

    def test_timeout_preserves_the_retry_key(self):
        scope = run_example()
        scope.update(TRIGGER_ID="agtch_demo", ACCESS_TOKEN="test-token")
        with patch("urllib.request.urlopen") as send:
            send.side_effect = [TimeoutError("test-token"), send.return_value]
            response = send.return_value.__enter__.return_value
            response.status = 202
            response.read.return_value = b"{}"
            result = scope["handle_source_event"](scope["source_event"], live=True)
            retry = scope["handle_source_event"](scope["source_event"], live=True)
        first, second = (call.args[0] for call in send.call_args_list)
        self.assertEqual(first.data, second.data)
        for request in (first, second):
            self.assertEqual(
                request.get_header("Idempotency-key"), scope["idempotency_key"]
            )
        self.assertIs(retry["queued"], True)
        self.assertIsNone(result["status"])
        self.assertIsNone(result["queued"])
        self.assertEqual(result["idempotency_key"], scope["idempotency_key"])
        self.assertIn("unknown", result["error"]["message"])
        self.assertNotIn("test-token", json.dumps(result))

    def test_interrupted_http_responses(self):
        scope = run_example()
        scope.update(TRIGGER_ID="agtch_demo", ACCESS_TOKEN="test-token")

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
                result = scope["handle_source_event"](scope["source_event"], live=True)
                self.assertEqual(result["status"], status)
                self.assertIsNone(result["queued"])
                self.assertEqual(result["idempotency_key"], scope["idempotency_key"])

    def test_lost_body_after_acceptance(self):
        scope = run_example()
        scope.update(TRIGGER_ID="agtch_demo", ACCESS_TOKEN="test-token")
        with patch("urllib.request.urlopen") as send:
            response = send.return_value.__enter__.return_value
            response.status = 202
            response.read.side_effect = IncompleteRead(b"partial")
            result = scope["handle_source_event"](scope["source_event"], live=True)
        self.assertEqual(result["status"], 202)
        self.assertIs(result["queued"], True)
        self.assertNotIn("conversation_url", result)
        send.assert_called_once()

    def test_unusable_link_preserves_acceptance(self):
        scope = run_example()
        scope.update(TRIGGER_ID="agtch_demo", ACCESS_TOKEN="test-token")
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
                result = scope["handle_source_event"](scope["source_event"], live=True)
                self.assertIs(result["queued"], True)
                self.assertNotIn("conversation_url", result)

    def test_missing_credentials(self):
        scope = run_example()
        with patch("urllib.request.urlopen") as send:
            with self.assertRaisesRegex(RuntimeError, "WORKSPACE_AGENT_TRIGGER_ID"):
                scope["handle_source_event"](scope["source_event"], live=True)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
