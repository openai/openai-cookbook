"""Check the real command and request construction without calling the API."""

import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import compare


def answer(text, status="completed"):
    return SimpleNamespace(status=status, output_text=text)


class ComparisonTests(unittest.TestCase):
    def test_default_never_constructs_a_client(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("sys.argv", ["compare.py"]),
            patch.object(compare, "OpenAI") as client,
            redirect_stdout(io.StringIO()) as output,
        ):
            compare.main()
        client.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["styles"], compare.STYLES)

    def test_live_requires_explicit_flag_and_key(self):
        for flag, key in [("--li", "test"), ("--live", " ")]:
            with (
                self.subTest(flag=flag),
                patch.dict(os.environ, {"OPENAI_API_KEY": key}),
                patch("sys.argv", ["compare.py", flag]),
                patch.object(compare, "OpenAI") as client,
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                compare.main()
            self.assertEqual(error.exception.code, 2)
            client.assert_not_called()

    def test_only_instructions_vary(self):
        client = MagicMock()
        names = ["professional", "efficient", "fact-based", "exploratory"]
        client.responses.create.side_effect = [answer(name) for name in names]
        self.assertEqual(compare.compare(client), {name: name for name in names})
        calls = client.responses.create.call_args_list
        self.assertEqual(len(calls), 4)
        instructions = set()
        for name, call in zip(names, calls, strict=True):
            expected = f"{compare.COMMON}\n{compare.STYLES[name]}"
            self.assertEqual(call.kwargs["instructions"], expected)
            instructions.add(expected)
            self.assertEqual(call.kwargs["input"], compare.QUESTION)
            self.assertEqual(call.kwargs["model"], "gpt-6.3-astra")
            self.assertIs(call.kwargs["store"], False)
            self.assertNotIn("tools", call.kwargs)
            self.assertNotIn("previous_response_id", call.kwargs)
            self.assertEqual(
                call.kwargs | {"instructions": ""},
                calls[0].kwargs | {"instructions": ""},
            )
        self.assertEqual(len(instructions), 4)

    def test_incomplete_or_empty_text_stops_the_comparison(self):
        for response in (answer("partial", "incomplete"), answer("   ")):
            client = MagicMock()
            client.responses.create.side_effect = [answer("first"), response]
            with self.assertRaisesRegex(SystemExit, "efficient"):
                compare.compare(client)
            self.assertEqual(client.responses.create.call_count, 2)

    def test_api_error_is_redacted_and_no_partial_result_is_printed(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("sys.argv", ["compare.py", "--live"]),
            patch.object(compare, "OpenAI") as factory,
            redirect_stdout(io.StringIO()) as output,
            self.assertRaises(SystemExit) as error,
        ):
            client = factory.return_value.__enter__.return_value
            client.responses.create.side_effect = [
                answer("first"),
                compare.OpenAIError("private details"),
            ]
            compare.main()
        self.assertNotIn("private details", str(error.exception))
        self.assertEqual(output.getvalue(), "")
        factory.return_value.__exit__.assert_called_once()

    def test_live_output_is_data(self):
        text = "<script>example</script>\n\x1b[31m"
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("sys.argv", ["compare.py", "--live"]),
            patch.object(compare, "OpenAI") as factory,
            redirect_stdout(io.StringIO()) as output,
        ):
            client = factory.return_value.__enter__.return_value
            client.responses.create.return_value = answer(text)
            compare.main()
        factory.assert_called_once_with(max_retries=0, timeout=60)
        self.assertNotIn("\x1b", output.getvalue())
        self.assertEqual(
            json.loads(output.getvalue()), dict.fromkeys(compare.STYLES, text)
        )
