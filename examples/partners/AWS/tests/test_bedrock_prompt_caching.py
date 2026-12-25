"""Exercise the Bedrock notebook's cache comparison with offline HTTP responses."""

import json
import unittest
from pathlib import Path

from openai import OpenAI

try:
    import httpx
except ImportError:
    import httpx2 as httpx


NOTEBOOK = Path(__file__).parents[1] / "openai_models_with_amazon_bedrock.ipynb"


def response(cached=0, total=3970, status="completed"):
    return {
        "status": status,
        "service_tier": "default",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Answer"}]}],
        "usage": {"input_tokens": total, "input_tokens_details": {"cached_tokens": cached}},
    }


class BedrockCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells = {
            cell["id"]: cell for cell in json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
        }

    def run_cell(self, cell_id):
        source = "".join(self.cells[cell_id]["source"])
        exec(compile(source, f"bedrock-{cell_id}", "exec"), self.scope)

    def setUp(self):
        self.requests = []
        self.replies = []

        def handle(request):
            self.requests.append(request)
            if request.method == "DELETE":
                return httpx.Response(200, json={"deleted": True})
            return self.replies.pop(0)

        self.scope = {"print": lambda *args: None}
        self.run_cell("d53dd7c9")  # Imports and display helpers
        client = OpenAI(
            api_key="offline",
            base_url="https://example.invalid/v1",
            http_client=httpx.Client(transport=httpx.MockTransport(handle)),
            max_retries=0,
        )
        self.addCleanup(client.close)
        self.scope.update(
            client=client,
            display=lambda item: None,
            env_value=lambda key: None,
            MODEL_ID="openai.gpt-5.4",
            PROMPT_CACHE_RETENTION="in_memory",
            API_TIMEOUT_SECONDS=10,
            MAX_RETRIES=0,
            FAIL_ON_CHECK_FAILURE=True,
            CLEAN_UP_STORED_RESPONSES=True,
            TRANSIENT_STATUS_CODES=set(),
        )
        self.run_cell("13c12262")  # Shared request and reporting helpers

    def compare(self, first, second):
        self.requests.clear()
        self.scope["RESULTS_SUMMARY"].clear()
        self.replies = [httpx.Response(200, json=first), second]
        self.run_cell("9a2c7825")  # Section 7
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0].content, self.requests[1].content)
        (check,) = self.scope["RESULTS_SUMMARY"]
        self.assertEqual(check["name"], "Prompt caching")
        return check

    def test_short_control_request_does_not_report_reuse(self):
        self.replies = [httpx.Response(200, json=response(total=183))]
        self.run_cell("1e6f45d6")  # Section 2.5
        checks = {row["name"]: row["status"] for row in self.scope["RESULTS_SUMMARY"]}
        self.assertNotIn("Prompt caching", checks)
        self.assertEqual(checks["Service tier"], "pass")

    def test_cache_outcomes(self):
        missing = response()
        del missing["usage"]["input_tokens_details"]
        for first, second, expected in [
            (response(), response(), "miss"),
            (response(), response(1280), "hit"),
            (response(), response(3970), "hit"),
            (response(1280), response(1280), "hit"),
            (response(1280), response(0), "miss"),
            (response(), missing, "warn"),
            (response(), response(3971), "warn"),
            (response(), response(-1), "warn"),
            (response(), response(True), "warn"),
            (response(), response(1.5), "warn"),
            (response(), response("1280"), "warn"),
            (response(), response(10, total=12), "warn"),
            (response(total=12), response(1280), "warn"),
            (response(), response(1280, status="failed"), "warn"),
        ]:
            with self.subTest(first=first, second=second):
                check = self.compare(first, httpx.Response(200, json=second))
                self.assertEqual(check["status"], expected)

    def test_miss_and_http_error_allow_cleanup_in_strict_mode(self):
        for reply in [httpx.Response(200, json=response()), httpx.Response(403, json={})]:
            with self.subTest(status=reply.status_code):
                self.scope["STORED_RESPONSE_IDS"] = ["resp_a", "resp_b"]
                check = self.compare(response(), reply)
                self.assertEqual(check["status"], "miss" if reply.status_code == 200 else "warn")
                self.run_cell("4cf13814")  # Section 11
                deleted = [r.url.path for r in self.requests if r.method == "DELETE"]
                self.assertEqual(deleted, ["/v1/responses/resp_a", "/v1/responses/resp_b"])
