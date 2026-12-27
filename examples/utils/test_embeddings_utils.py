# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "numpy==2.5.5",
#     "openai==3.76.1",
#     "pandas==3.1.2",
#     "plotly==7.2.0",
#     "scikit-learn==1.10.0",
#     "scipy==1.18.1",
#     "socksio==1.0.0",
# ]
# ///

"""Run offline with uv run --no-env-file examples/utils/test_embeddings_utils.py."""

import asyncio
import base64
import json
import os
import runpy
import struct
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openai import AsyncOpenAI, BadRequestError, RateLimitError


class EmbeddingsHandler(BaseHTTPRequestHandler):
    # Keep connections open to expose accidental reuse across event loops.
    protocol_version = "HTTP/1.1"
    requests = []
    overlap = threading.Event()

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.requests.append(body)
        model = body["model"]
        status = 200
        if model == "concurrent":
            if len(self.requests) == 2:
                self.overlap.set()
            if not self.overlap.wait(timeout=5):
                status = 400
        elif model == "invalid":
            status = 400
        elif model == "rate-limited":
            status = 429

        if status == 200:
            data = []
            for i in range(len(body["input"])):
                vector = [float(i), 0.5]
                if body.get("encoding_format") == "base64":
                    vector = base64.b64encode(struct.pack("<ff", *vector)).decode()
                data.append({"object": "embedding", "index": i, "embedding": vector})
            response = {
                "object": "list",
                "model": model,
                "data": data,
                "usage": {"prompt_tokens": 2, "total_tokens": 2},
            }
        else:
            response = {"error": {"message": model, "type": "invalid_request_error"}}

        encoded = json.dumps(response).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        if status == 429:
            self.send_header("retry-after-ms", "1")
        self.end_headers()
        self.wfile.write(encoded)


class EmbeddingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = cls.enterClassContext(
            ThreadingHTTPServer(("127.0.0.1", 0), EmbeddingsHandler)
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        cls.enterClassContext(
            patch.dict(
                os.environ,
                OPENAI_API_KEY="offline-test",
                OPENAI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
            )
        )
        # Exercise the real client setup without caching the module for other tests.
        path = Path(__file__).with_name("embeddings_utils.py")
        cls.helpers = SimpleNamespace(**runpy.run_path(str(path)))
        cls.addClassCleanup(cls.helpers.client.close)

    def setUp(self):
        self.requests = EmbeddingsHandler.requests
        self.requests.clear()
        EmbeddingsHandler.overlap.clear()

    def test_separate_event_loops(self):
        single = asyncio.run(self.helpers.aget_embedding("one\nline"))
        batch = asyncio.run(self.helpers.aget_embeddings(["two", "three\nlines"]))
        self.assertEqual(single, [0.0, 0.5])
        self.assertEqual(batch, [[0.0, 0.5], [1.0, 0.5]])
        self.assertEqual(
            [r["input"] for r in self.requests], [["one line"], ["two", "three lines"]]
        )
        self.assertEqual(
            [r["model"] for r in self.requests], ["text-embedding-3-small"] * 2
        )

    def test_requests_can_overlap(self):
        async def run():
            return await asyncio.gather(
                self.helpers.aget_embedding("one", model="concurrent"),
                self.helpers.aget_embeddings(["two"], model="concurrent"),
            )

        self.assertEqual(asyncio.run(run()), [[0.0, 0.5], [[0.0, 0.5]]])
        self.assertEqual(len(self.requests), 2)

    def test_caller_owns_client_after_error_and_success(self):
        async def run():
            async with AsyncOpenAI(max_retries=0) as shared:
                with self.assertRaises(RateLimitError):
                    await self.helpers.aget_embedding(
                        "one", "rate-limited", async_client=shared
                    )
                self.assertEqual(len(self.requests), 1)
                result = await self.helpers.aget_embeddings(
                    ["two\nlines"],
                    "custom",
                    async_client=shared,
                    dimensions=2,
                    encoding_format="float",
                )
                self.assertEqual(result, [[0.0, 0.5]])
                self.assertFalse(shared.is_closed())

        asyncio.run(run())
        self.assertEqual(
            self.requests[1],
            {
                "input": ["two lines"],
                "model": "custom",
                "dimensions": 2,
                "encoding_format": "float",
            },
        )

    def test_default_client_retries_five_times(self):
        with self.assertRaises(RateLimitError):
            asyncio.run(self.helpers.aget_embedding("one", "rate-limited"))
        self.assertEqual(len(self.requests), 6)

    def test_bad_requests_are_not_retried(self):
        with self.assertRaisesRegex(BadRequestError, "invalid"):
            asyncio.run(self.helpers.aget_embeddings(["one"], model="invalid"))
        self.assertEqual(len(self.requests), 1)

    def test_oversized_batch_sends_no_request(self):
        with self.assertRaisesRegex(AssertionError, "batch size"):
            asyncio.run(self.helpers.aget_embeddings(["text"] * 2049))
        self.assertEqual(self.requests, [])

    def test_sync_and_async_encodings_match(self):
        for fmt in ("float", "base64"):
            with self.subTest(encoding_format=fmt):
                options = {"encoding_format": fmt}
                single = self.helpers.get_embedding("one", **options)
                batch = self.helpers.get_embeddings(["one", "two"], **options)
                self.assertIsInstance(single, str if fmt == "base64" else list)
                self.assertEqual(
                    asyncio.run(self.helpers.aget_embedding("one", **options)), single
                )
                self.assertEqual(
                    asyncio.run(
                        self.helpers.aget_embeddings(["one", "two"], **options)
                    ),
                    batch,
                )


if __name__ == "__main__":
    unittest.main()
