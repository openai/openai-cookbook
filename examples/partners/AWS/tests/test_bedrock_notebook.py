"""Offline checks for the Bedrock notebook. No credentials or service calls."""

import ast
import base64
import builtins
import json
from pathlib import Path
import shlex
import subprocess
from types import SimpleNamespace
import unittest


NOTEBOOK = (
    Path(__file__).resolve().parents[1] / "openai_models_with_amazon_bedrock.ipynb"
)


class BedrockNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells = json.loads(NOTEBOOK.read_text())["cells"]

    def test_curl_expands_environment_token_and_preserves_payload(self):
        cell = next(
            c for c in self.cells if "def build_curl_command(" in "".join(c["source"])
        )
        node = next(
            n
            for n in ast.parse("".join(cell["source"])).body
            if isinstance(n, ast.FunctionDef) and n.name == "build_curl_command"
        )
        namespace = {
            "Any": object,
            "json": json,
            "shlex": shlex,
            "RESPONSES_URL": "https://example.invalid/responses",
        }
        exec(
            compile(ast.Module(body=[node], type_ignores=[]), "notebook", "exec"),
            namespace,
        )
        payload = {"input": "Maya's $literal note", "store": False}
        command = namespace["build_curl_command"](payload)
        self.assertNotIn("offline-token", command)
        # Replace curl with an argv printer: no network process is invoked.
        result = subprocess.run(
            ["/bin/sh", "-c", "curl() { printf '%s\\0' \"$@\"; }; " + command],
            env={"AWS_BEARER_TOKEN_BEDROCK": "offline-token"},
            check=True,
            capture_output=True,
        )
        arguments = result.stdout.decode().split("\0")[:-1]
        self.assertIn("Authorization: Bearer offline-token", arguments)
        self.assertEqual(json.loads(arguments[arguments.index("-d") + 1]), payload)

    def test_prompt_cache_verdict_rejects_invalid_usage_counts(self):
        cell = next(
            c for c in self.cells if "cache_counts_consistent =" in "".join(c["source"])
        )
        cases = [
            (1800, 1, "pass"),
            (1800, 1800, "pass"),
            (1800, 0, "warn"),
            (1800, 1801, "warn"),
            (1800, -1, "warn"),
            (1800, None, "warn"),
            (1800, True, "warn"),
            (1800, 1.5, "warn"),
            (1800, "1", "warn"),
            (0, 1, "warn"),
            (None, 1, "warn"),
            (True, 1, "warn"),
            (1800.0, 1, "warn"),
            ("1800", 1, "warn"),
        ]
        for total, cached, expected in cases:
            with self.subTest(total=total, cached=cached):
                checks = []
                requests = []
                warnings = []
                responses = iter([
                    {"input_tokens": 1800},
                    {"input_tokens": total, "cached_input_tokens": cached},
                ])

                def respond(**payload):
                    requests.append(json.dumps(payload, sort_keys=True))
                    return next(responses)

                namespace = {
                    "json": json,
                    "MODEL_ID": "offline",
                    "PROMPT_CACHE_RETENTION": "24h",
                    "require": lambda ok, message: self.assertTrue(ok, message),
                    "create_response": respond,
                    "summarize_response": lambda response: response,
                    "output_text": lambda response: "Offline answer",
                    "pd": SimpleNamespace(DataFrame=lambda rows: rows),
                    "record_check": lambda name, status, detail: checks.append(status),
                    "warn_or_raise": lambda ok, message: warnings.append(ok),
                    "handle_example_error": lambda *args: self.fail(str(args)),
                }
                for name in (
                    "print_request_shape", "print_labeled_json", "record_response",
                    "print_labeled_text", "print_label", "display_wrapped_table",
                    "print_key_takeaway",
                ):
                    namespace[name] = lambda *args, **kwargs: None
                exec(compile("".join(cell["source"]), "cache-cell", "exec"), namespace)
                self.assertEqual(checks, [expected])
                self.assertEqual(warnings, [expected == "pass"])
                self.assertEqual(len(requests), 2)
                self.assertEqual(requests[0], requests[1])

    def test_pdf_result_accepts_populated_collection_fields(self):
        self.assertEqual(
            self.run_pdf_result({"policy_options": ["expedited replacement"]}), "pass"
        )

    def test_pdf_result_warns_for_empty_fields(self):
        for value in (None, "", []):
            with self.subTest(value=value):
                self.assertEqual(self.run_pdf_result({"policy_options": value}), "warn")

    def test_encrypted_reasoning_requires_returned_content_for_a_pass(self):
        cell = next(
            c for c in self.cells if "encrypted_turn_payload =" in "".join(c["source"])
        )
        for encrypted in (False, True):
            with self.subTest(encrypted=encrypted):
                checks = []
                response = {
                    "output": [{"type": "reasoning", "encrypted_content": "opaque"}]
                    if encrypted
                    else []
                }
                namespace = {
                    "MODEL_ID": "offline",
                    "builtins": builtins,
                    "create_response": lambda **kwargs: response,
                    "response_items": lambda value: value["output"],
                    "output_text": lambda value: "Mock follow-up answer",
                    "record_check": lambda name, status, detail: checks.append(status),
                    "handle_example_error": lambda *args: self.fail(str(args)),
                }
                for name in (
                    "print_request_shape",
                    "record_response",
                    "print_labeled_json",
                    "print_labeled_text",
                    "print_response_summary",
                    "print_key_takeaway",
                ):
                    namespace[name] = lambda *args: None
                exec(
                    compile("".join(cell["source"]), "notebook-reasoning-cell", "exec"),
                    namespace,
                )
                self.assertEqual(checks, ["pass" if encrypted else "warn"])

    def run_pdf_result(self, extra):
        cell = next(
            c for c in self.cells if "def make_simple_pdf(" in "".join(c["source"])
        )
        result = {
            "ticket_id": "TICKET-7429",
            "customer": "Maya Chen",
            "order_id": "ORDER-8831",
            "product": "Standing desk replacement",
            **extra,
        }
        checks = []
        namespace = {
            "base64": base64,
            "builtins": builtins,
            "json": json,
            "Any": object,
            "MODEL_ID": "offline",
            "create_response": lambda **kwargs: object(),
            "output_text": lambda response: json.dumps(result),
            "record_check": lambda name, status, detail: checks.append(
                (status, detail)
            ),
            "handle_example_error": lambda *args: self.fail(str(args)),
        }
        for name in (
            "print_labeled_text",
            "print_request_shape",
            "print_labeled_json",
            "record_response",
            "print_response_summary",
            "print_key_takeaway",
        ):
            namespace[name] = lambda *args: None
        exec(compile("".join(cell["source"]), "notebook-pdf-cell", "exec"), namespace)
        self.assertEqual(len(checks), 1)
        self.assertNotIn("error", checks[0][1], checks[0][1])
        return checks[0][0]


if __name__ == "__main__":
    unittest.main()
