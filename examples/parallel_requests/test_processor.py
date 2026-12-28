# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "aiohttp==3.14.5",
#     "tiktoken==0.14.0",
# ]
# ///

"""Run with uv run --no-env-file examples/parallel_requests/test_processor.py."""

import asyncio
import io
import json
import logging
import os
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import ClientSession

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import api_request_parallel_processor as processor

SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "example_requests_to_parallel_process.jsonl"
)
OK = {"data": [{"embedding": [0.25]}]}
LIMITED = {"error": {"code": "rate_limit_exceeded"}}


@asynccontextmanager
async def response(status=200, data=OK, headers=None, *, read_error=None, raw=None):
    async def decode(*, content_type, loads=json.loads):
        if read_error is not None:
            raise read_error
        return loads(raw if raw is not None else json.dumps(data))

    yield SimpleNamespace(status=status, headers=headers or {}, json=decode)


class InputTests(unittest.TestCase):
    def setUp(self):
        # One character per token keeps these tests independent of tokenizer downloads.
        self.enterContext(
            patch.object(
                processor.tiktoken,
                "get_encoding",
                return_value=SimpleNamespace(encode_ordinary=list),
            )
        )

    def test_cli_results_path(self):
        for source, explicit, expected in [
            ("requests.jsonl", None, "requests_results.jsonl"),
            ("requests.ndjson", None, "requests_results.jsonl"),
            ("requests", None, "requests_results.jsonl"),
            ("dir.jsonl/batch.v2.jsonl", None, "dir.jsonl/batch.v2_results.jsonl"),
            ("archive.jsonl.jsonl", None, "archive.jsonl_results.jsonl"),
            ("requests.ndjson", "custom/out.txt", "custom/out.txt"),
            ("requests.jsonl", "custom/out.jsonl", "custom/out.jsonl"),
        ]:
            argv = ["processor", "--requests_filepath", source]
            if explicit is not None:
                argv.extend(["--save_filepath", explicit])
            with (
                self.subTest(source=source, explicit=explicit),
                patch.object(sys, "argv", argv),
                patch.object(
                    processor, "process_api_requests_from_file", return_value=0
                ) as process,
            ):
                processor.main()
                process.assert_awaited_once()
                options = process.await_args_list[0].kwargs
                self.assertEqual(options["requests_filepath"], Path(source))
                self.assertEqual(options["save_filepath"], Path(expected))

    def test_embeddings_and_token_id_batches(self):
        for value, expected in [
            ("abc", 3),
            (["abc", "d"], 4),
            ([0, 1], 2),
            ([[5], [6, 7]], 3),
        ]:
            with self.subTest(value=value):
                self.assertEqual(
                    processor.num_tokens_consumed_from_request(
                        {"input": value}, "embeddings", "stub"
                    ),
                    expected,
                )
        for value in ["", [""], [], [-1], [True], [[1], "two"], [1, "two"]]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                processor.num_tokens_consumed_from_request(
                    {"input": value}, "embeddings", "stub"
                )

    def test_generation_reserves_requested_output_per_choice_and_prompt(self):
        row = {
            "messages": [{"role": "user", "content": "hello"}],
            "max_completion_tokens": 1024,
            "n": 2,
        }
        count = processor.num_tokens_consumed_from_request(
            row, "chat/completions", "stub"
        )
        self.assertEqual(count, 2 + 4 + 4 + 5 + 2048)
        for explicit in [
            {"response_format": {"type": "text"}},
            {"response_format": {"type": "json_object"}},
            {"modalities": ["text"]},
        ]:
            with self.subTest(explicit=explicit):
                self.assertEqual(
                    processor.num_tokens_consumed_from_request(
                        row | explicit, "chat/completions", "stub"
                    ),
                    count,
                )
        legacy = {"prompt": ["a", "bc"], "best_of": 3, "max_tokens": 20}
        self.assertEqual(
            processor.num_tokens_consumed_from_request(legacy, "completions", "stub"),
            123,
        )
        for key in [
            {"max_completion_tokens": None},
            {"stream": True},
            {"tools": []},
            {"web_search_options": {"search_context_size": "high"}},
            {"model": "gpt-5-search-api"},
            {"response_format": {"type": "json_schema"}},
            {"modalities": ["text", "audio"]},
            {"messages": [{"role": "user", "content": [{}]}]},
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                processor.num_tokens_consumed_from_request(
                    row | key, "chat/completions", "stub"
                )

    def test_zero_output_for_legacy_prompt_scoring(self):
        estimate = processor.num_tokens_consumed_from_request
        job = {"prompt": "abc", "echo": True, "logprobs": 1, "max_tokens": 0}
        self.assertEqual(estimate(job, "completions", "stub"), 3)
        for invalid in ({"max_tokens": False}, {"max_tokens": -1}, {"echo": False}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                estimate(job | invalid, "completions", "stub")

    def test_completion_suffix_counts_once_per_prompt(self):
        estimate = processor.num_tokens_consumed_from_request
        job = {"prompt": ["x", "y"], "max_tokens": 1, "suffix": "z" * 2000}
        self.assertEqual(estimate(job, "completions", "stub"), 4004)

    def test_url_and_credential_selection(self):
        parse = processor.api_endpoint_from_url
        self.assertEqual(
            parse(processor.DEFAULT_URL + "?note=chat/completions"), "embeddings"
        )
        azure = "https://tenant.openai.azure.com/openai/deployments/demo/chat/completions?api-version=test"
        self.assertEqual(parse(azure), "chat/completions")
        with patch.dict(
            os.environ,
            {"OPENAI_API_KEY": "test", "AZURE_OPENAI_API_KEY": "other"},
            clear=True,
        ):
            self.assertEqual(
                processor.request_headers(processor.DEFAULT_URL, None),
                {"Authorization": "Bearer test"},
            )
            self.assertEqual(
                processor.request_headers(azure, None), {"api-key": "other"}
            )
            for host in [
                "api.openai.com.example.org",
                "example.org",
                "api.openai.com:444",
            ]:
                with self.subTest(host=host), self.assertRaises(ValueError):
                    processor.request_headers(f"https://{host}/v1/embeddings", None)
        for url in [
            "http://api.openai.com/v1/embeddings",
            "https://example.com",
            "https://api.openai.com@other.example/v1/embeddings",
            processor.DEFAULT_URL + "#ignored",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                parse(url)

    def test_delays_use_milliseconds_seconds_http_date_and_bounded_fallback(self):
        delay = processor.retry_delay
        self.assertEqual(delay({"retry-after-ms": "500", "Retry-After": "9"}, 0), 0.5)
        self.assertEqual(delay({"retry-after-ms": "nan", "Retry-After": "5"}, 0), 5)
        with patch.object(processor.time, "time", return_value=1):
            self.assertEqual(
                delay({"Retry-After": "Thu, 01 Jan 1970 00:00:11 GMT"}, 0), 10
            )
        self.assertTrue(0 < delay({"Retry-After": "invalid"}, 10000) <= 32)


class FileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.input = folder / "input"
        self.output = folder / "output"
        self.input.write_text('{"model":"test","input":"hello"}\n', encoding="utf-8")
        self.enterContext(
            patch.object(
                processor.tiktoken,
                "get_encoding",
                return_value=SimpleNamespace(encode_ordinary=list),
            )
        )
        self.client = self.enterContext(
            patch.object(processor.aiohttp, "ClientSession")
        )
        self.post = MagicMock()
        self.client.return_value.__aenter__.return_value.post = self.post
        self.post.side_effect = lambda *args, **kwargs: response()
        self.opts = dict(
            requests_filepath=self.input,
            save_filepath=self.output,
            request_url=processor.DEFAULT_URL,
            api_key="test",
            max_requests_per_minute=1000,
            max_tokens_per_minute=10000,
            token_encoding_name=processor.DEFAULT_ENCODING,
            max_attempts=3,
            logging_level=logging.WARNING,
        )

    async def process(self, **options):
        async with asyncio.timeout(3):
            return await processor.process_api_requests_from_file(
                **(self.opts | options)
            )

    def results(self):
        return [
            json.loads(line)
            for line in self.output.read_text(encoding="utf-8").splitlines()
        ]

    async def test_dry_run_checks_bundled_data_without_client_or_output(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            await self.process(requests_filepath=SAMPLE, dry_run=True, api_key=None)
        self.assertIn("3 requests", buf.getvalue())
        self.assertFalse(self.output.exists())
        self.client.assert_not_called()
        self.assertEqual(
            [json.loads(line)["model"] for line in SAMPLE.read_text().splitlines()],
            ["text-embedding-3-small"] * 3,
        )

    async def test_empty_explicit_key_does_not_use_the_environment(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "other-project"}):
            with self.assertRaises(ValueError):
                await self.process(api_key="")
            self.client.assert_not_called()
            self.assertFalse(self.output.exists())
            await self.process(api_key=None)
            self.assertEqual(
                self.post.call_args.kwargs["headers"],
                {"Authorization": "Bearer other-project"},
            )

    async def test_https_proxy_respects_no_proxy_and_keeps_api_key_on_post(self):
        proxy = "http://proxy.example:3128"
        url = "https://tenant.openai.azure.com/openai/deployments/demo/embeddings"
        for bypass, expected in [("other.example", proxy), ("openai.azure.com", None)]:
            with (
                self.subTest(bypass=bypass),
                patch.dict(
                    os.environ, {"https_proxy": proxy, "no_proxy": bypass}, clear=True
                ),
            ):
                await self.process(
                    request_url=url, save_filepath=self.output.with_name(bypass)
                )
                options = self.client.call_args.kwargs
                self.assertEqual(options.get("proxy"), expected)
                self.assertFalse(options.get("trust_env"))
                self.assertNotIn("headers", options)
                self.assertEqual(
                    self.post.call_args.kwargs["headers"], {"api-key": "test"}
                )

    async def test_slow_chat_response_is_saved_without_replaying(self):
        row = {
            "model": "test",
            "messages": [{"role": "user", "content": "hello"}],
            "max_completion_tokens": 100,
        }
        reply = {"choices": [{"message": {"content": "hi"}}]}
        self.input.write_text(json.dumps(row) + "\n", encoding="utf-8")

        def slow_post(session, url, **kwargs):
            # Simulate 90 seconds to first headers using the effective timeout.
            timeout = kwargs.get("timeout", session.timeout)
            if any(
                limit and limit < 90 for limit in (timeout.total, timeout.sock_read)
            ):
                raise TimeoutError
            return response(data=reply)

        self.client.side_effect = ClientSession
        with (
            patch.object(
                ClientSession, "post", autospec=True, side_effect=slow_post
            ) as post,
            patch.object(processor, "retry_delay", return_value=0),
        ):
            failures = await self.process(
                request_url="https://api.openai.com/v1/chat/completions"
            )
        post.assert_called_once()
        self.assertEqual(failures, 0)
        self.assertEqual(self.results(), [[row, reply]])

    async def test_rejects_invalid_limits_before_opening_input(self):
        bad_rates = (0, -1, 0.5, float("nan"), float("inf"), float("-inf"))
        for name, values in [
            ("max_requests_per_minute", bad_rates),
            ("max_tokens_per_minute", bad_rates),
            ("max_attempts", (0, -1, 1.5, float("nan"), float("inf"), True)),
            ("concurrency", (0, 65)),
        ]:
            for value in values:
                with (
                    self.subTest(name=name, value=value),
                    self.assertRaises(ValueError),
                ):
                    await self.process(
                        requests_filepath=self.input.with_name("missing"),
                        **{name: value},
                    )
        self.client.assert_not_called()
        self.assertFalse(self.output.exists())

    async def test_accepts_minimum_and_fractional_budgets(self):
        self.input.write_text('{"model":"test","input":"x"}\n', encoding="utf-8")
        for rate in (1, 1.5):
            with self.subTest(rate=rate):
                self.post.reset_mock()
                failures = await self.process(
                    save_filepath=self.output.with_name(f"output-{rate}"),
                    max_requests_per_minute=rate,
                    max_tokens_per_minute=rate,
                    max_attempts=1,
                )
                self.assertEqual(failures, 0)
                self.post.assert_called_once()

    async def test_rejects_oversize_before_dispatch(self):
        with self.assertRaisesRegex(ValueError, "Line 1 needs 5 tokens"):
            await self.process(max_tokens_per_minute=4)
        self.post.assert_not_called()

    async def test_input_diagnostics_omit_contents_and_use_physical_lines(self):
        self.input.write_bytes(
            b'{"model":"test","input":"ok"}\n{"input": "private\xff"}\n'
        )
        with self.assertRaisesRegex(ValueError, "line 2") as error:
            await self.process(dry_run=True)
        self.assertNotIn("private", str(error.exception))
        self.client.assert_not_called()

    async def test_metadata_stays_local_even_when_empty(self):
        notes = [{}, 0, False, None, {"id": "東京"}]
        self.input.write_text(
            "".join(
                json.dumps(
                    {"model": "test", "input": "café", "metadata": note},
                    ensure_ascii=False,
                )
                + "\n"
                for note in notes
            ),
            encoding="utf-8",
        )
        self.assertEqual(await self.process(concurrency=1), 0)
        self.assertEqual(
            self.results(),
            [[{"model": "test", "input": "café"}, OK, note] for note in notes],
        )
        for call in self.post.call_args_list:
            self.assertEqual(
                call.kwargs,
                {
                    "json": {"model": "test", "input": "café"},
                    "headers": {"Authorization": "Bearer test"},
                    "allow_redirects": False,
                },
            )
        if os.name == "posix":
            self.assertFalse(self.output.stat().st_mode & 0o077)

    async def test_does_not_append_to_input_or_existing_results(self):
        original = self.input.read_bytes()
        self.output.write_text("untouched")
        for path in [self.output, self.input]:
            with self.subTest(path=path), self.assertRaises(FileExistsError):
                await self.process(save_filepath=path)
        self.assertEqual(self.input.read_bytes(), original)
        self.assertEqual(self.output.read_text(), "untouched")
        self.post.assert_not_called()

    async def test_workers_are_bounded_and_each_line_finishes_once(self):
        self.input.write_text(
            "".join(
                json.dumps({"model": "test", "input": str(i)}) + "\n" for i in range(40)
            )
        )
        occupied = peak = 0

        @asynccontextmanager
        async def slow_post(*args, **kwargs):
            nonlocal occupied, peak
            occupied += 1
            peak = max(peak, occupied)
            await asyncio.sleep(0)
            async with response() as item:
                yield item
            occupied -= 1

        self.post.side_effect = slow_post
        await self.process(concurrency=3)
        self.assertEqual(peak, 3)
        self.assertEqual(
            sorted(int(body["input"]) for body, result in self.results()),
            list(range(40)),
        )

    async def test_retry_consumes_request_and_token_capacity_and_obeys_cooldown(self):
        now = 100.0

        async def wait(delay):
            nonlocal now
            now += delay

        self.post.side_effect = [
            response(429, LIMITED, {"retry-after-ms": "2500"}),
            response(503, {}, {"Retry-After": "1"}),
            response(),
        ]
        with (
            patch.object(processor, "time", SimpleNamespace(monotonic=lambda: now)),
            patch.object(processor.asyncio, "sleep", wait),
        ):
            self.assertEqual(
                await self.process(max_requests_per_minute=2, max_tokens_per_minute=10),
                0,
            )
        self.assertAlmostEqual(now, 130, places=2)
        self.assertEqual(self.post.call_count, 3)
        self.assertEqual(self.results(), [[{"model": "test", "input": "hello"}, OK]])

    async def test_embedding_count_must_match_inputs_without_replay(self):
        pair = {
            "data": [
                {"index": 0, "embedding": [0.25]},
                {"index": 1, "embedding": [0.5]},
            ]
        }
        error = ["Unexpected response."]
        # Input, HTTP 200 payload, expected JSONL result.
        cases = [
            ("one", pair, error),
            (["one"], pair, error),
            (["one", "two"], OK, error),
            (["one", "two"], pair, pair),
            ([0, 1], OK, OK),
            ([0, 1], pair, error),
            ([[0, 1]], OK, OK),
            ([[0], [1, 2]], pair, pair),
            ([[0], [1, 2], [3]], pair, error),
        ]
        self.input.write_text(
            "".join(
                json.dumps({"model": "test", "input": value}) + "\n"
                for value, _, _ in cases
            ),
            encoding="utf-8",
        )
        self.post.side_effect = [response(data=reply) for _, reply, _ in cases]
        with self.assertLogs(level="ERROR"):
            self.assertEqual(await self.process(concurrency=1), 5)
        self.assertEqual(self.post.call_count, len(cases))
        self.assertEqual(
            self.results(),
            [[{"model": "test", "input": value}, result] for value, _, result in cases],
        )

    async def test_completion_choice_counts_without_replay(self):
        def reply(count):
            return {"choices": [{"index": i} for i in range(count)]}

        chat = {
            "messages": [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Hello"},
            ],
            "max_completion_tokens": 10,
        }
        cases = [
            ("completions", {"prompt": "hello", "n": 2}, 2),
            ("completions", {"prompt": ["a", "b"]}, 2),
            ("completions", {"prompt": ["a", "b", "c"], "n": 2}, 6),
            ("completions", {"prompt": [0, 1], "best_of": 2}, 1),
            ("completions", {"prompt": [[0], [1, 2]], "n": 2, "best_of": 3}, 4),
            ("chat/completions", chat, 1),
            ("chat/completions", chat | {"n": 2}, 2),
        ]
        error = ["Unexpected response."]
        for i, (endpoint, params, expected) in enumerate(cases):
            with (
                self.subTest(endpoint=endpoint, params=params),
                self.assertLogs(level="ERROR"),
            ):
                row = {"model": "test", **params}
                self.input.write_text((json.dumps(row) + "\n") * 3, encoding="utf-8")
                self.output = self.input.with_name(f"output-{i}")
                self.post.reset_mock()
                self.post.side_effect = [
                    response(data=reply(count))
                    for count in (expected - 1, expected, expected + 1)
                ]
                failures = await self.process(
                    request_url=f"https://api.openai.com/v1/{endpoint}",
                    save_filepath=self.output,
                    concurrency=1,
                )
                self.assertEqual(self.post.call_count, 3)
                self.assertEqual(
                    self.results(), [[row, error], [row, reply(expected)], [row, error]]
                )
                self.assertEqual(failures, 2)

    async def test_nonfinite_success_responses_do_not_stop_other_rows(self):
        numbers = ("NaN", "Infinity", "-Infinity", "1e400", "-1e400", "0.25", "1e-3")
        rows = [{"model": "test", "input": str(i)} for i in range(len(numbers))]
        self.input.write_text(
            "".join(json.dumps(row) + "\n" for row in rows),
            encoding="utf-8",
        )

        self.post.side_effect = [
            response(raw='{"data":[{"embedding":[' + number + "]}]}")
            for number in numbers
        ]
        with self.assertLogs(level="ERROR"):
            self.assertEqual(await self.process(concurrency=1), 5)
        self.assertEqual(self.post.call_count, len(rows))
        self.assertEqual(
            self.results(),
            [[row, ["Unexpected response."]] for row in rows[:5]]
            + [[rows[5], OK], [rows[6], {"data": [{"embedding": [0.001]}]}]],
        )

    async def test_nonfinite_usage_fails_but_quoted_numbers_are_text(self):
        row = {"model": "test", "prompt": "hello"}
        reply = {"choices": [{"text": "NaN, Infinity, 1e400"}]}
        self.input.write_text((json.dumps(row) + "\n") * 2)
        self.post.side_effect = [
            response(201, raw='{"choices":[{}],"usage":{"tokens":1e400}}'),
            response(data=reply),
        ]
        with self.assertLogs(level="ERROR"):
            failures = await self.process(
                request_url="https://api.openai.com/v1/completions", concurrency=1
            )
        self.assertEqual(failures, 1)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(
            self.results(), [[row, ["Unexpected response."]], [row, reply]]
        )

    async def test_nonfinite_detail_does_not_hide_quota_error(self):
        self.post.side_effect = [
            response(429, raw='{"error":{"code":"insufficient_quota","limit":NaN}}')
        ]
        with self.assertRaisesRegex(ValueError, "HTTP 429"):
            await self.process()
        self.post.assert_called_once()

    async def test_no_retry_on_redirect_stop_header_or_bad_payload(self):
        self.input.write_text('{"model":"test","input":"sensitive"}\n' * 4)
        self.post.side_effect = [
            response(400, {"error": {"message": "private"}}),
            response(307),
            response(503, {}, {"x-should-retry": "false"}),
            response(200, {"data": "unexpected"}),
        ]
        with self.assertLogs(level="ERROR") as logs:
            self.assertEqual(await self.process(concurrency=1), 4)
        self.assertEqual(self.post.call_count, 4)
        self.assertTrue(all(isinstance(items[1], list) for items in self.results()))
        self.assertNotIn("sensitive", str(logs.output))
        self.assertNotIn("private", str(logs.output) + self.output.read_text())

    async def test_credentials_and_quota_stop_scheduling(self):
        self.input.write_text('{"model":"test","input":"first"}\n' * 3)
        for status, code in [
            (401, "invalid_api_key"),
            (429, "insufficient_quota"),
            (429, "credit_balance_exhausted"),
            (429, "project_spend_limit_exceeded"),
        ]:
            self.post.reset_mock()
            self.post.side_effect = [response(status, {"error": {"code": code}})]
            with (
                self.subTest(status=status),
                self.assertRaisesRegex(ValueError, f"HTTP {status}"),
            ):
                await self.process(
                    concurrency=1, save_filepath=self.output.with_suffix(f".{code}")
                )
            self.post.assert_called_once()

    async def test_missing_model_fails_except_on_deployment_urls(self):
        self.input.write_text('{"input":"text"}\n')
        with self.assertRaisesRegex(ValueError, "line 1"):
            await self.process(dry_run=True)
        with redirect_stdout(io.StringIO()):
            await self.process(
                dry_run=True,
                request_url="https://tenant.openai.azure.com/openai/deployments/demo/embeddings",
            )
        self.client.assert_not_called()

    async def test_transport_retry_exhaustion(self):
        self.post.side_effect = TimeoutError("do not log")
        with (
            patch.object(processor.asyncio, "sleep", AsyncMock()),
            self.assertLogs(level="ERROR"),
        ):
            self.assertEqual(await self.process(max_attempts=2), 1)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(len(self.results()[0][1]), 2)
        self.assertNotIn("do not log", self.output.read_text())

    async def test_throttle_without_error_code_also_delays_the_next_row(self):
        now = 100.0

        async def wait(delay):
            nonlocal now
            now += delay

        self.input.write_text('{"model":"test","input":"hello"}\n' * 2)
        headers = {"Retry-After": "3", "x-should-retry": "false"}
        self.post.side_effect = [response(429, {}, headers), response()]
        with (
            patch.object(processor, "time", SimpleNamespace(monotonic=lambda: now)),
            patch.object(processor.asyncio, "sleep", wait),
            self.assertLogs(level="ERROR"),
        ):
            self.assertEqual(await self.process(concurrency=1, max_attempts=2), 1)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(now, 103)
        self.assertEqual(self.results()[0][1], ["HTTP 429"])

    async def test_401_stops_other_workers_before_reading_the_body(self):
        self.input.write_text('{"model":"test","input":"hello"}\n' * 3)
        self.post.side_effect = [
            response(401, read_error=AssertionError("401 body was read")),
            response(),
            response(),
        ]
        with self.assertRaisesRegex(ValueError, "HTTP 401"):
            await self.process(concurrency=2)
        self.post.assert_called_once()

    async def test_stop_headers_survive_truncated_bodies(self):
        self.input.write_text('{"model":"test","input":"hello"}\n' * 2)
        for status, error in [
            (401, TimeoutError()),
            (429, processor.aiohttp.ClientPayloadError()),
            (503, TimeoutError()),
            (500, TimeoutError()),
        ]:
            self.post.reset_mock()
            self.post.side_effect = [
                response(
                    status,
                    {},
                    {"Retry-After": "90", "x-should-retry": "false"},
                    read_error=error,
                ),
                response(),
            ]
            with (
                self.subTest(status=status),
                self.assertRaisesRegex(
                    ValueError, "HTTP 401" if status == 401 else "Defer"
                ),
            ):
                await self.process(
                    concurrency=1,
                    max_attempts=1,
                    save_filepath=self.output.with_suffix(f".{status}"),
                )
            self.post.assert_called_once()

    async def test_server_delay_over_limit_does_not_retry_early(self):
        self.post.side_effect = [
            response(429, {"error": {"code": "429"}}, {"Retry-After": "90"})
        ]
        with self.assertRaisesRegex(ValueError, "Defer"):
            await self.process()
        self.assertEqual(self.post.call_count, 1)

    async def test_save_error_prevents_new_calls_and_further_writes(self):
        self.input.write_text('{"model":"test","input":"hello"}\n' * 10)

        @asynccontextmanager
        async def concurrent_post(*args, **kwargs):
            await asyncio.sleep(0)
            async with response() as reply:
                yield reply

        self.post.side_effect = concurrent_post
        for operation in ("write", "flush"):
            with self.subTest(operation=operation):
                self.post.reset_mock()
                sink = MagicMock()
                sink.__enter__.return_value = sink
                getattr(sink, operation).side_effect = [
                    OSError("result file full"),
                    None,
                    None,
                ]
                with (
                    patch.object(
                        processor,
                        "open",
                        side_effect=[self.input.open("rb"), sink],
                        create=True,
                    ),
                    self.assertRaisesRegex(OSError, "result file full"),
                ):
                    await self.process(concurrency=3)
                self.assertEqual(self.post.call_count, 3)
                sink.write.assert_called_once()
                sink.__exit__.assert_called_once()

    async def test_worker_failure_does_not_hang(self):
        self.post.side_effect = RuntimeError("worker failed")
        with self.assertRaisesRegex(RuntimeError, "worker failed"):
            await self.process()
        self.client.return_value.__aexit__.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
