"""Run offline from this directory with python -m unittest test_customer_request_routing.

Set RUN_LIVE_ROUTING=1 and OPENAI_API_KEY to include one paid prediction.
"""

import contextlib
from email.message import Message
import http.client
import io
import json
import os
from pathlib import Path
import runpy
import sys
import subprocess
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import urllib.response

import routing
from routing import (API_URL, MODEL, QUESTION, SOURCE_TO_ROUTE, build_request,
                     parse_prediction, request_prediction, load_demo_messages)


EXAMPLE = Path(__file__).resolve().parent
ANSWER = {"answers": [{"type": "choice", "name": "route",
                       "choice": "card_delivery", "confidence": 0.92}]}


class RoutingTests(unittest.TestCase):
    def test_preview_never_sends_even_with_credentials(self):
        script = str(EXAMPLE / "run_customer_request_routing.py")
        for extra, count in (([], 10), (["--message", "Lost my card"], 1)):
            output = io.StringIO()
            with (
                self.subTest(extra=extra),
                patch.dict(os.environ, {"OPENAI_API_KEY": "never-print-this"}),
                patch.object(sys, "argv", [script, "--preview", *extra]),
                patch("routing.request_prediction") as send,
                contextlib.redirect_stdout(output),
            ):
                runpy.run_path(script, run_name="__main__")
                send.assert_not_called()
                self.assertEqual(output.getvalue().count(json.dumps(MODEL)), count)
                self.assertNotIn("never-print-this", output.getvalue())
                self.assertNotIn("LIVE API RESPONSE", output.getvalue())

    def test_wrapper_preview_needs_no_key(self):
        result = subprocess.run(
            ["bash", str(EXAMPLE / "run_demo.sh"), "--message", "Test", "--preview"],
            env={key: val for key, val in os.environ.items() if key != "OPENAI_API_KEY"},
            input="", text=True, capture_output=True, check=True, timeout=10,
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
                    env=environment, input="", capture_output=True, text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--message", result.stdout)
                self.assertNotIn("Paste API key", result.stdout + result.stderr)
                self.assertNotIn("Starting live routing", result.stdout)

    @unittest.skipIf(sys.version_info < (3, 11), "Isolated safe-path check requires Python 3.11+")
    def test_cli_imports_adjacent_helper_in_isolated_mode(self):
        result = subprocess.run(
            [sys.executable, "-I", str(EXAMPLE / "run_customer_request_routing.py"), "--help"],
            cwd="/", capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--message", result.stdout)

    def test_request_contract_and_no_key_in_body(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            with patch("routing._OPENER.open", return_value=io.BytesIO(json.dumps(ANSWER).encode())) as send:
                response, latency = request_prediction("My new card is late.")
        send.assert_called_once()
        request = send.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(set(body), {"model", "input", "questions"})
        self.assertEqual((request.full_url, request.method, body["model"]), (API_URL, "POST", MODEL))
        self.assertEqual(body["input"], "My new card is late.")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-only-placeholder")
        self.assertNotIn("test-only-placeholder", request.data.decode())
        self.assertEqual(parse_prediction(response), ("card_delivery", 0.92))
        self.assertGreaterEqual(latency, 0)

    def test_redirects_do_not_forward_authenticated_requests(self):
        # Feed redirects through the real urllib opener without using a network.
        for code in (301, 302, 303, 307, 308):
            requests = []

            class RedirectingHTTPSHandler(urllib.request.HTTPSHandler):
                def https_open(self, request):
                    requests.append(request)
                    headers = Message()
                    headers["Location"] = "https://example.org/redirect-target"
                    response = urllib.response.addinfourl(
                        io.BytesIO(b""), headers, request.full_url, code,
                    )
                    response.msg = "Redirect"
                    return response

            opener = urllib.request.build_opener(
                routing._RejectRedirects(), RedirectingHTTPSHandler(),
            )
            with self.subTest(code=code), patch("routing._OPENER", opener):
                with self.assertRaisesRegex(RuntimeError, f"HTTP {code}"):
                    request_prediction("My card is late.", api_key="test-only-placeholder")
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0].full_url, API_URL)

    def test_custom_queue_is_accepted_from_the_same_question(self):
        question = json.loads(json.dumps(QUESTION))
        question["choices"][0]["value"] = "billing"
        response = {"answers": [{"type": "choice", "name": "route",
                                 "choice": "billing", "confidence": 0.92}]}
        with patch("routing.QUESTION", question):
            choices = build_request("Why was I charged a fee?")["questions"][0]["choices"]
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
        for answer in [None, {}, {"answers": []}, {"answers": [None]},
                       {"answers": [{"type": "refusal", "name": "route"}]}]:
            self.assertEqual(parse_prediction(answer), (None, None))
        for confidence in [True, None, "0.9", -1, 2, float("nan"), float("inf"),
                           -float("inf"), 10**400, -(10**400)]:
            answer = {"answers": [{"type": "choice", "name": "route",
                                    "choice": "card_delivery", "confidence": confidence}]}
            self.assertEqual(parse_prediction(answer), (None, None))
        for field, value in [("name", "wrong_question"), ("choice", "unknown")]:
            answer = json.loads(json.dumps(ANSWER))
            answer["answers"][0][field] = value
            self.assertEqual(parse_prediction(answer), (None, None))

    def test_http_network_and_invalid_json_errors_are_not_retried(self):
        errors = [urllib.error.HTTPError(API_URL, 429, "limited", {}, None),
                  urllib.error.URLError("offline")]
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            for error in errors:
                with patch("routing._OPENER.open", side_effect=error) as send:
                    with self.assertRaisesRegex(RuntimeError, "no automatic retry"):
                        request_prediction("My card is late.")
                    send.assert_called_once()
            with patch("routing._OPENER.open", return_value=io.BytesIO(b"invalid JSON")) as send:
                with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
                    request_prediction("My card is late.")
                send.assert_called_once()

    def test_response_body_errors_are_reported_without_retry(self):
        errors = (
            TimeoutError(),
            ConnectionResetError(),
            http.client.IncompleteRead(b'{"answers":', 5),
        )
        for error in errors:
            response = io.BytesIO()
            with (
                self.subTest(error=type(error).__name__),
                patch("routing._OPENER.open", return_value=response) as send,
                patch.object(response, "read", side_effect=error),
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "Decisions network request failed; no automatic retry"
                ):
                    request_prediction("My card is late.", api_key="test-only-placeholder")
                send.assert_called_once()

    def test_cli_custom_message_makes_one_request_and_displays_response(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            with patch.object(sys, "argv", ["demo", "--message", "My card is late."]):
                with patch("routing._OPENER.open", return_value=io.BytesIO(json.dumps(ANSWER).encode())) as send:
                    with contextlib.redirect_stdout(output):
                        runpy.run_path(str(EXAMPLE / "run_customer_request_routing.py"), run_name="__main__")
        send.assert_called_once()
        self.assertIn("LIVE API RESPONSE", output.getvalue())
        self.assertIn('"route": "card_delivery"', output.getvalue())
        self.assertNotIn("test-only-placeholder", output.getvalue())

    def test_bundled_messages_cover_four_queues(self):
        cases = load_demo_messages()
        self.assertEqual(len(cases), 10)
        self.assertEqual(len({case["id"] for case in cases}), 10)
        self.assertEqual({case["source_label"] for case in cases}, set(SOURCE_TO_ROUTE))
        self.assertTrue(all(case["message"].strip() for case in cases))

    def test_malformed_last_case_stops_before_first_billable_request(self):
        for field, value in [("id", None), ("id", "  "), ("id", []), ("source_label", {})]:
            cases = load_demo_messages()
            if value is None:
                del cases[-1][field]
            else:
                cases[-1][field] = value
            with self.subTest(field=field, value=value), contextlib.ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}))
                stack.enter_context(patch.object(sys, "argv", ["demo"]))
                stack.enter_context(patch.object(
                    Path, "read_text", return_value=json.dumps({"messages": cases})
                ))
                send = stack.enter_context(patch("routing._OPENER.open"))
                with self.assertRaisesRegex(ValueError, "Invalid bundled"):
                    runpy.run_path(str(EXAMPLE / "run_customer_request_routing.py"), run_name="__main__")
                send.assert_not_called()

    @unittest.skipUnless(os.environ.get("RUN_LIVE_ROUTING") == "1", "requires paid API access")
    def test_live_prediction_for_one_public_message(self):
        message = load_demo_messages()[0]["message"]
        response, _ = request_prediction(message)
        route, confidence = parse_prediction(response)
        self.assertIn(route, SOURCE_TO_ROUTE.values())
        self.assertIsNotNone(confidence)

    def test_default_cli_makes_ten_model_requests(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only-placeholder"}):
            with patch.object(sys, "argv", ["demo"]):
                with patch("routing._OPENER.open", side_effect=lambda *a, **k: io.BytesIO(json.dumps(ANSWER).encode())) as send:
                    with contextlib.redirect_stdout(io.StringIO()):
                        runpy.run_path(str(EXAMPLE / "run_customer_request_routing.py"), run_name="__main__")
        self.assertEqual(send.call_count, 10)
        for call, case in zip(send.call_args_list, load_demo_messages()):
            body = json.loads(call.args[0].data)
            self.assertEqual(set(body), {"model", "input", "questions"})
            self.assertEqual(body["input"], case["message"])

    def test_cli_missing_key_stops_before_network(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with patch.object(sys, "argv", ["demo"]):
                with patch("routing._OPENER.open") as send:
                    with contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as stopped:
                            runpy.run_path(str(EXAMPLE / "run_customer_request_routing.py"), run_name="__main__")
        self.assertEqual(stopped.exception.code, 2)
        send.assert_not_called()

    def test_notebook_empty_key_stops_before_model_requests(self):
        notebook = json.loads((EXAMPLE / "customer_request_routing.ipynb").read_text())
        cases = [{"id": str(i), "message": f"public sample {i}", "source_label": "card_arrival"}
                 for i in range(10)]
        scope = {}
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with patch.object(Path, "cwd", return_value=EXAMPLE):
                with patch("routing.load_demo_messages", return_value=cases):
                    with patch("getpass.getpass", return_value=""):
                        with patch("routing._OPENER.open") as send:
                            with contextlib.redirect_stdout(io.StringIO()):
                                with self.assertRaisesRegex(RuntimeError, "No key supplied"):
                                    for cell in notebook["cells"]:
                                        if cell["cell_type"] == "code":
                                            exec(compile("".join(cell["source"]), "routing-notebook", "exec"), scope)
        send.assert_not_called()
        self.assertEqual(scope["outputs"], [])
        self.assertIsNone(scope["api_key"])
        self.assertEqual(len(QUESTION["choices"]), 4)

    def test_notebook_hidden_key_is_not_printed_and_cleared_after_requests(self):
        notebook = json.loads((EXAMPLE / "customer_request_routing.ipynb").read_text())
        cases = [{"id": str(i), "message": f"public sample {i}", "source_label": "card_arrival"}
                 for i in range(10)]
        for fail in [False, True]:
            scope = {}
            output = io.StringIO()
            network_result = (urllib.error.URLError("offline") if fail else
                              lambda *a, **k: io.BytesIO(json.dumps(ANSWER).encode()))
            with self.subTest(fail=fail):
                with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
                    with patch.object(Path, "cwd", return_value=EXAMPLE):
                        with patch("getpass.getpass", return_value="hidden-test-placeholder") as prompt:
                            with patch("routing.load_demo_messages", return_value=cases):
                                with patch("routing._OPENER.open", side_effect=network_result) as send:
                                    with contextlib.redirect_stdout(output):
                                        try:
                                            for cell in notebook["cells"]:
                                                if cell["cell_type"] == "code":
                                                    source = "".join(cell["source"])
                                                    exec(compile(source, "routing-notebook", "exec"), scope)
                                        except RuntimeError:
                                            if not fail:
                                                raise
            prompt.assert_called_once()
            self.assertEqual(send.call_count, 1 if fail else 10)
            self.assertIsNone(scope["api_key"])
            self.assertNotIn("hidden-test-placeholder", output.getvalue())
            if not fail:
                self.assertEqual(send.call_args.args[0].get_header("Authorization"),
                                 "Bearer hidden-test-placeholder")


if __name__ == "__main__":
    unittest.main()
