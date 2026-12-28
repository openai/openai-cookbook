"""Run offline with the unittest discovery command in README.md.

Set RUN_LIVE_ROUTING=1 and OPENAI_API_KEY to include one paid prediction.
"""

import contextlib
import http.client
import io
import json
import os
import runpy
import subprocess
import sys
import unittest
import urllib.error
import urllib.request
import urllib.response
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import routing
from routing import (
    API_URL,
    MODEL,
    QUESTION,
    SOURCE_TO_ROUTE,
    build_request,
    load_demo_messages,
    parse_prediction,
    request_prediction,
)

EXAMPLE = Path(__file__).resolve().parent
ANSWER = {
    "answers": [
        {
            "type": "choice",
            "name": "route",
            "choice": "card_delivery",
            "confidence": 0.92,
        }
    ]
}


class RoutingTests(unittest.TestCase):
    def test_preview_never_sends_even_with_credentials(self):
        script = str(EXAMPLE / "run_customer_request_routing.py")
        for extra, count in (
            ([], 10),
            (["--preview"], 10),
            (["--message", "Lost my card"], 1),
        ):
            output = io.StringIO()
            with (
                self.subTest(extra=extra),
                patch.dict(os.environ, {"OPENAI_API_KEY": "never-print-this"}),
                patch.object(sys, "argv", [script, *extra]),
                patch("routing.request_prediction") as send,
                contextlib.redirect_stdout(output),
            ):
                runpy.run_path(script, run_name="__main__")
                send.assert_not_called()
                self.assertEqual(output.getvalue().count(json.dumps(MODEL)), count)
                self.assertNotIn("never-print-this", output.getvalue())
                self.assertNotIn("Live routing", output.getvalue())

    def test_wrapper_preview_needs_no_key(self):
        result = subprocess.run(
            ["bash", str(EXAMPLE / "run_demo.sh"), "--message", "Test", "--preview"],
            env={
                key: val for key, val in os.environ.items() if key != "OPENAI_API_KEY"
            },
            input="",
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        self.assertIn("Offline preview", result.stdout)
        self.assertIn('"input": "Test"', result.stdout)
        self.assertNotIn("Starting live", result.stdout)

    def test_launcher_help_does_not_require_a_key(self):
        environment = dict(os.environ)
        environment.pop("OPENAI_API_KEY", None)
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                result = subprocess.run(
                    ["bash", str(EXAMPLE / "run_demo.sh"), flag],
                    env=environment,
                    input="",
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--message", result.stdout)
                self.assertNotIn("Paste API key", result.stdout + result.stderr)
                self.assertNotIn("Live routing", result.stdout)

    @unittest.skipIf(
        sys.version_info < (3, 11), "Isolated safe-path check requires Python 3.11+"
    )
    def test_cli_imports_adjacent_helper_in_isolated_mode(self):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(EXAMPLE / "run_customer_request_routing.py"),
                "--help",
            ],
            cwd="/",
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--message", result.stdout)

    def test_request_contract_and_no_key_in_body(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            with patch(
                "routing._OPENER.open",
                return_value=io.BytesIO(json.dumps(ANSWER).encode()),
            ) as send:
                response, latency = request_prediction("My new card is late.")
        send.assert_called_once()
        request = send.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(set(body), {"model", "input", "questions"})
        self.assertEqual(
            (request.full_url, request.method, body["model"]), (API_URL, "POST", MODEL)
        )
        self.assertEqual(body["input"], "My new card is late.")
        self.assertEqual(
            request.get_header("Authorization"), "Bearer test-only-placeholder"
        )
        self.assertNotIn("test-only-placeholder", request.data.decode())
        self.assertEqual(parse_prediction(response), ("card_delivery", 0.92))
        self.assertGreaterEqual(latency, 0)

    def test_redirects_do_not_forward_authenticated_requests(self):
        # Feed redirects through the real urllib opener without using a network.
        class RedirectingHTTPSHandler(urllib.request.HTTPSHandler):
            def __init__(self, code):
                super().__init__()
                self.code = code
                self.requests = []

            def https_open(self, request):
                self.requests.append(request)
                headers = Message()
                headers["Location"] = "https://example.org/redirect-target"
                response = urllib.response.addinfourl(
                    io.BytesIO(b""),
                    headers,
                    request.full_url,
                    self.code,
                )
                response.msg = "Redirect"
                return response

        for code in (301, 302, 303, 307, 308):
            handler = RedirectingHTTPSHandler(code)
            opener = urllib.request.build_opener(routing._RejectRedirects(), handler)
            with self.subTest(code=code), patch("routing._OPENER", opener):
                with self.assertRaisesRegex(RuntimeError, f"HTTP {code}"):
                    request_prediction(
                        "My card is late.", api_key="test-only-placeholder"
                    )
            self.assertEqual(len(handler.requests), 1)
            self.assertEqual(handler.requests[0].full_url, API_URL)

    def test_custom_queue_is_accepted_from_the_same_question(self):
        question = json.loads(json.dumps(QUESTION))
        question["choices"][0]["value"] = "billing"
        response = {
            "answers": [
                {
                    "type": "choice",
                    "name": "route",
                    "choice": "billing",
                    "confidence": 0.92,
                }
            ]
        }
        with patch("routing.QUESTION", question):
            choices = build_request("Why was I charged a fee?")["questions"][0][
                "choices"
            ]
            self.assertEqual(choices[0]["value"], "billing")
            self.assertEqual(parse_prediction(response), ("billing", 0.92))

    def test_missing_key_and_empty_message_stop_before_network(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with patch("routing._OPENER.open") as send:
                with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                    request_prediction("My card is late.")
                send.assert_not_called()
        for message in [None, "", "  "]:
            with self.assertRaises(ValueError):
                build_request(message)

    def test_refusals_and_invalid_answers_go_to_review(self):
        for answer in [
            None,
            {},
            {"answers": []},
            {"answers": [None]},
            {"answers": [{"type": "refusal", "name": "route"}]},
        ]:
            self.assertEqual(parse_prediction(answer), (None, None))
        for confidence in [
            True,
            None,
            "0.9",
            -1,
            2,
            float("nan"),
            float("inf"),
            -float("inf"),
            10**400,
            -(10**400),
        ]:
            answer = {
                "answers": [
                    {
                        "type": "choice",
                        "name": "route",
                        "choice": "card_delivery",
                        "confidence": confidence,
                    }
                ]
            }
            self.assertEqual(parse_prediction(answer), (None, None))
        for field, value in [("name", "wrong_question"), ("choice", "unknown")]:
            answer = json.loads(json.dumps(ANSWER))
            answer["answers"][0][field] = value
            self.assertEqual(parse_prediction(answer), (None, None))

    def test_http_error_preserves_status_and_closes_response_without_retry(self):
        body = io.BytesIO(b"private response")
        error = urllib.error.HTTPError(API_URL, 429, "limited", Message(), body)
        with (
            patch("routing._OPENER.open", side_effect=error) as send,
            self.assertRaises(routing.RoutingError) as raised,
        ):
            request_prediction("My card is late.", api_key="test-only-placeholder")
        self.assertEqual(
            str(raised.exception),
            "Decisions request failed with HTTP 429. No automatic retry",
        )
        send.assert_called_once()
        self.assertTrue(body.closed)

    def test_invalid_json_and_encoding_are_reported_without_retry(self):
        for body in (b"invalid JSON", b'{"answers": "\xff"}'):
            response = io.BytesIO(body)
            with (
                self.subTest(body=body),
                patch("routing._OPENER.open", return_value=response) as send,
            ):
                with self.assertRaises(routing.RoutingError) as raised:
                    request_prediction(
                        "My card is late.", api_key="test-only-placeholder"
                    )
                self.assertEqual(
                    str(raised.exception),
                    "Decisions returned invalid JSON. No automatic retry",
                )
                send.assert_called_once()
                self.assertTrue(response.closed)

    def test_response_body_errors_are_reported_without_retry(self):
        errors = (
            TimeoutError("private"),
            ConnectionResetError("private"),
            http.client.IncompleteRead(b'{"answers":', 5),
        )
        for error in errors:
            response = io.BytesIO()
            with (
                self.subTest(error=type(error).__name__),
                patch("routing._OPENER.open", return_value=response) as send,
                patch.object(response, "read", side_effect=error) as read,
            ):
                with self.assertRaises(routing.RoutingError) as raised:
                    request_prediction(
                        "My card is late.", api_key="test-only-placeholder"
                    )
                self.assertEqual(
                    str(raised.exception),
                    "Decisions network request failed. No automatic retry",
                )
                self.assertTrue(raised.exception.__suppress_context__)
                send.assert_called_once()
                read.assert_called_once()
                self.assertTrue(response.closed)

    def test_live_custom_message_displays_only_the_result(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            with patch.object(
                sys, "argv", ["demo", "--live", "--message", "My card is late."]
            ):
                with patch(
                    "routing._OPENER.open",
                    return_value=io.BytesIO(json.dumps(ANSWER).encode()),
                ) as send:
                    with contextlib.redirect_stdout(output):
                        runpy.run_path(
                            str(EXAMPLE / "run_customer_request_routing.py"),
                            run_name="__main__",
                        )
        send.assert_called_once()
        self.assertNotIn("My card is late.", output.getvalue())
        self.assertNotIn('"answers"', output.getvalue())
        self.assertIn('"route": "card_delivery"', output.getvalue())
        self.assertNotIn("test-only-placeholder", output.getvalue())

    def test_bundled_messages_cover_four_queues(self):
        cases = load_demo_messages()
        self.assertEqual(len(cases), 10)
        self.assertEqual(len({case["id"] for case in cases}), 10)
        self.assertEqual({case["source_label"] for case in cases}, set(SOURCE_TO_ROUTE))
        self.assertTrue(all(case["message"].strip() for case in cases))

    def test_malformed_last_case_stops_before_first_billable_request(self):
        for field, value in [
            ("id", None),
            ("id", "  "),
            ("id", []),
            ("source_label", {}),
        ]:
            cases = load_demo_messages()
            if value is None:
                del cases[-1][field]
            else:
                cases[-1][field] = value
            with (
                self.subTest(field=field, value=value),
                contextlib.ExitStack() as stack,
            ):
                stack.enter_context(
                    patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"})
                )
                stack.enter_context(patch.object(sys, "argv", ["demo", "--live"]))
                stack.enter_context(
                    patch.object(
                        Path, "read_text", return_value=json.dumps({"messages": cases})
                    )
                )
                send = stack.enter_context(patch("routing._OPENER.open"))
                errors = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
                with self.assertRaises(SystemExit) as stopped:
                    runpy.run_path(
                        str(EXAMPLE / "run_customer_request_routing.py"),
                        run_name="__main__",
                    )
                self.assertEqual(stopped.exception.code, 2)
                self.assertIn("No requests sent", errors.getvalue())
                send.assert_not_called()

    @unittest.skipUnless(
        os.environ.get("RUN_LIVE_ROUTING") == "1", "requires paid API access"
    )
    def test_live_prediction_for_one_public_message(self):
        message = load_demo_messages()[0]["message"]
        response, _ = request_prediction(message)
        route, confidence = parse_prediction(response)
        self.assertIn(route, SOURCE_TO_ROUTE.values())
        self.assertIsNotNone(confidence)

    def test_live_cli_makes_ten_model_requests(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            with patch.object(sys, "argv", ["demo", "--live"]):
                with patch(
                    "routing._OPENER.open",
                    side_effect=lambda *a, **k: io.BytesIO(json.dumps(ANSWER).encode()),
                ) as send:
                    with contextlib.redirect_stdout(io.StringIO()) as output:
                        runpy.run_path(
                            str(EXAMPLE / "run_customer_request_routing.py"),
                            run_name="__main__",
                        )
        self.assertEqual(send.call_count, 10)
        results = [
            json.loads(line)
            for line in output.getvalue().splitlines()
            if line.startswith("{")
        ]
        self.assertEqual(
            [item["id"] for item in results],
            [case["id"] for case in load_demo_messages()],
        )
        for call, case in zip(send.call_args_list, load_demo_messages(), strict=True):
            body = json.loads(call.args[0].data)
            self.assertEqual(set(body), {"model", "input", "questions"})
            self.assertEqual(body["input"], case["message"])

    def test_cli_missing_key_stops_before_network(self):
        for extra in ([], ["--message", "private input"]):
            with self.subTest(extra=extra):
                with (
                    patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
                    patch.object(sys, "argv", ["demo", "--live", *extra]),
                    patch("routing._OPENER.open") as send,
                    contextlib.redirect_stderr(io.StringIO()) as errors,
                    self.assertRaises(SystemExit) as stopped,
                ):
                    runpy.run_path(
                        str(EXAMPLE / "run_customer_request_routing.py"),
                        run_name="__main__",
                    )
                self.assertEqual(stopped.exception.code, 2)
                send.assert_not_called()
                self.assertIn("OPENAI_API_KEY", errors.getvalue())
                self.assertIn("same command", errors.getvalue())
                self.assertNotIn("run_demo.sh --live", errors.getvalue())
                self.assertNotIn("private input", errors.getvalue())

    def test_wrapper_defaults_to_preview_and_never_reads_a_piped_key(self):
        env = os.environ.copy()
        env.pop("OPENAI_API_KEY", None)
        for args in ([], ["--live"]):
            result = subprocess.run(
                ["bash", str(EXAMPLE / "run_demo.sh"), *args],
                env=env,
                input="",
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
            if args:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("No requests sent", result.stderr)
            else:
                self.assertEqual(result.returncode, 0)
                self.assertIn("Example 10/10", result.stdout)
                self.assertIn("Offline preview", result.stdout)

    def test_explicit_live_flag_required(self):
        for flags in (["--li"], ["--live", "--preview"], ["--live", "--message", " "]):
            with (
                self.subTest(flags=flags),
                patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}),
                patch.object(sys, "argv", ["demo", *flags]),
                patch("routing._OPENER.open") as send,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as stopped,
            ):
                runpy.run_path(
                    str(EXAMPLE / "run_customer_request_routing.py"),
                    run_name="__main__",
                )
            self.assertEqual(stopped.exception.code, 2)
            send.assert_not_called()

    def test_malformed_key_rejected_before_network(self):
        for key in ("", " ", "abc\ndef", "abc\x00", "clé", "has spaces"):
            with (
                self.subTest(key=key),
                patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}),
                patch("routing._OPENER.open") as send,
                self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"),
            ):
                request_prediction("Example", api_key=key)
            send.assert_not_called()

    def test_cli_stops_on_network_failure_without_printing_raw_diagnostics(self):
        for kind in (TimeoutError, RuntimeError, ValueError):
            with (
                self.subTest(error=kind.__name__),
                patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}),
                patch.object(sys, "argv", ["demo", "--live"]),
                patch("routing._OPENER.open", side_effect=kind("private")) as send,
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as stopped,
            ):
                runpy.run_path(
                    str(EXAMPLE / "run_customer_request_routing.py"),
                    run_name="__main__",
                )
            self.assertEqual(stopped.exception.code, 1)
            send.assert_called_once()
            self.assertIn("Example 1 failed", errors.getvalue())
            self.assertNotIn("private", output.getvalue() + errors.getvalue())
            self.assertNotIn("Traceback", errors.getvalue())

    def test_live_refusal_goes_to_review_and_failure_stops_batch(self):
        refusal = {
            "answers": [{"type": "refusal", "name": "route", "reason": "private"}]
        }
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}),
            patch.object(sys, "argv", ["demo", "--live"]),
            patch(
                "routing._OPENER.open",
                side_effect=[
                    io.BytesIO(json.dumps(refusal).encode()),
                    urllib.error.URLError("private"),
                ],
            ) as send,
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit) as stopped,
        ):
            runpy.run_path(
                str(EXAMPLE / "run_customer_request_routing.py"), run_name="__main__"
            )
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(send.call_count, 2)
        row = next(
            json.loads(line)
            for line in output.getvalue().splitlines()
            if line.startswith("{")
        )
        self.assertEqual(row["route"], "human_review")
        self.assertIsNone(row["confidence"])
        self.assertIn(
            "Example 2 failed. Decisions network request failed. No automatic retry",
            errors.getvalue(),
        )
        for value in ("private", "test-only-placeholder", "Traceback"):
            self.assertNotIn(value, output.getvalue() + errors.getvalue())


if __name__ == "__main__":
    unittest.main()
