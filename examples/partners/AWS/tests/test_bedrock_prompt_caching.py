"""Exercise the Bedrock example's cache comparison with offline HTTP responses."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from openai import OpenAI

from examples.partners.AWS import bedrock_responses as tour

try:
    import httpx2 as httpx
except ImportError:
    import httpx


MODEL = "openai.gpt-5.4"


def response(cached=0, total=3970, status="completed"):
    return {
        "status": status,
        "service_tier": "default",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "Answer"}]}
        ],
        "usage": {
            "input_tokens": total,
            "input_tokens_details": {"cached_tokens": cached},
        },
    }


class BedrockCacheTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.replies = []

        def handle(request):
            self.requests.append(request)
            if request.method == "DELETE":
                return httpx.Response(200, json={"deleted": True})
            return self.replies.pop(0)

        self.enterContext(redirect_stdout(io.StringIO()))
        for setting, value in {
            "RESULTS_SUMMARY": [],
            "EXAMPLE_RESPONSES": [],
            "STORED_RESPONSE_IDS": [],
            "MAX_RETRIES": 0,
            "FAIL_ON_CHECK_FAILURE": True,
            "CLEAN_UP_STORED_RESPONSES": True,
        }.items():
            self.enterContext(patch.object(tour, setting, value))
        self.client = OpenAI(
            api_key="offline",
            base_url="https://example.invalid/v1",
            http_client=httpx.Client(transport=httpx.MockTransport(handle)),
            max_retries=0,
        )
        self.addCleanup(self.client.close)

    def compare(self, first, second):
        self.requests.clear()
        tour.RESULTS_SUMMARY.clear()
        self.replies = [httpx.Response(200, json=first), second]
        tour.compare_prompt_cache(self.client, MODEL)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0].content, self.requests[1].content)
        payload = json.loads(self.requests[0].content)
        self.assertEqual(payload["prompt_cache_retention"], "in_memory")
        self.assertFalse(payload["store"])
        (check,) = tour.RESULTS_SUMMARY
        self.assertEqual(check["name"], "Prompt caching")
        return check

    def test_short_control_request_does_not_report_reuse(self):
        self.replies = [httpx.Response(200, json=response(total=183))]
        tour.show_model_controls(self.client, MODEL)
        checks = {row["name"]: row["status"] for row in tour.RESULTS_SUMMARY}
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
            (response(status="incomplete"), response(1024), "warn"),
            (response(total=1024), response(1024, total=1024), "hit"),
            (response(), response(1024, total=1024.5), "warn"),
        ]:
            with self.subTest(first=first, second=second):
                check = self.compare(first, httpx.Response(200, json=second))
                self.assertEqual(check["status"], expected)
                if expected != "warn":
                    self.assertIn(f"Cache {expected}", check["detail"])

    def test_miss_and_http_error_allow_cleanup_in_strict_mode(self):
        for reply in [
            httpx.Response(200, json=response()),
            httpx.Response(403, json={}),
        ]:
            with self.subTest(status=reply.status_code):
                tour.STORED_RESPONSE_IDS[:] = ["resp_a", "resp_b"]
                check = self.compare(response(), reply)
                self.assertEqual(
                    check["status"], "miss" if reply.status_code == 200 else "warn"
                )
                tour.cleanup_stored_responses(self.client)
                deleted = [r.url.path for r in self.requests if r.method == "DELETE"]
                self.assertEqual(
                    deleted, ["/v1/responses/resp_a", "/v1/responses/resp_b"]
                )
