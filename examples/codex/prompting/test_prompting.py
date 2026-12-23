"""Offline checks for the Codex prompting comparison."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from openai import OpenAIError
from openai.types.responses import Response

import prompting as demo

BUTTON = '<button onClick={() => console.log("cancel clicked")}>Cancel</button>'
DIFF = f"@@\n {demo.CLICK}\n+      {BUTTON}\n     </div>"
EXPECTED = demo.PAGE.replace("    </div>", f"      {BUTTON}\n    </div>")


def update(**overrides):
    return {
        "type": "apply_patch_call",
        "call_id": "call_1",
        "id": "ap_1",
        "status": "completed",
        "operation": {
            "type": "update_file",
            "path": "app/page.tsx",
            "diff": DIFF,
            **overrides,
        },
    }


def insert(line=BUTTON):
    return {
        "type": "custom_tool_call",
        "name": "insert_button",
        "call_id": "call_2",
        "input": line,
    }


def response(*items, status="completed"):
    return Response.model_validate(
        dict(
            id="resp_1",
            object="response",
            created_at=0,
            model=demo.MODEL,
            tools=[],
            tool_choice="required",
            parallel_tool_calls=False,
            status=status,
            output=list(items),
        )
    )


class PromptingTests(unittest.TestCase):
    def test_both_edits_produce_the_same_complete_file(self):
        reasoning = {"type": "reasoning", "id": "rs_1", "summary": []}
        self.assertEqual(
            demo.checked_page(response(reasoning, update()), demo.PATCH), EXPECTED
        )
        self.assertEqual(demo.checked_page(response(insert()), demo.INSERT), EXPECTED)

    def test_rejects_unsafe_path_and_file_operations(self):
        for call in (
            update(path="../app/page.tsx"),
            update(type="create_file"),
            {**update(), "operation": {"type": "delete_file", "path": demo.PATH}},
        ):
            with self.subTest(call=call), self.assertRaises(ValueError):
                demo.checked_page(response(call), demo.PATCH)

    def test_requires_one_completed_call_to_the_expected_tool(self):
        for reply in (
            response(),
            response(update(), update()),
            response(update(), status="incomplete"),
            response({**update(), "status": "in_progress"}),
            response(insert()),
        ):
            with self.assertRaises(ValueError):
                demo.checked_page(reply, demo.PATCH)
        with self.assertRaises(ValueError):
            demo.checked_page(response({**insert(), "name": "other"}), demo.INSERT)

    def test_rejects_unrelated_edits_and_bad_context(self):
        for diff in (
            DIFF.replace("     </div>", "-    </div>"),
            DIFF.replace("Click me", "Missing"),
            "",
        ):
            with self.assertRaises(ValueError):
                demo.checked_page(response(update(diff=diff)), demo.PATCH)
        with self.assertRaises(ValueError):
            demo.checked_page(response(insert(BUTTON + "\nextra")), demo.INSERT)

    def test_preview_never_opens_a_client(self):
        with (
            patch.object(demo, "OpenAI") as client,
            patch("sys.argv", ["prompting.py"]),
            redirect_stdout(io.StringIO()) as out,
        ):
            demo.main()
        client.assert_not_called()
        self.assertIn(demo.PAGE, out.getvalue())
        self.assertNotIn(BUTTON, out.getvalue())

    def test_missing_key_fails_before_client_creation(self):
        with (
            patch.dict(demo.os.environ, {}, clear=True),
            patch.object(demo, "OpenAI") as client,
            patch("sys.argv", ["prompting.py", "--live"]),
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as exit_code,
        ):
            demo.main()
        client.assert_not_called()
        self.assertNotEqual(exit_code.exception.code, 0)
        self.assertIn("OPENAI_API_KEY", err.getvalue())

    @patch.dict(demo.os.environ, OPENAI_API_KEY="unused")
    @patch("sys.argv", ["prompting.py", "--live"])
    @patch.object(demo, "OpenAI")
    def test_live_command_contract(self, client):
        create = client.return_value.__enter__.return_value.responses.create
        create.side_effect = [response(update()), response(insert())]
        with redirect_stdout(io.StringIO()) as out:
            demo.main()
        self.assertEqual(out.getvalue().count("verified one Cancel"), 2)
        self.assertEqual(create.call_count, 2)
        for call, tool in zip(
            create.call_args_list, [demo.PATCH, demo.INSERT], strict=True
        ):
            self.assertEqual(call.kwargs["tools"], [tool])
            self.assertEqual(call.kwargs["input"], demo.PROMPT)
            self.assertEqual(call.kwargs["model"], demo.MODEL)
            self.assertFalse(call.kwargs["store"])
            self.assertFalse(call.kwargs["parallel_tool_calls"])
            self.assertEqual(call.kwargs["tool_choice"], "required")

    @patch.dict(demo.os.environ, OPENAI_API_KEY="unused")
    @patch("sys.argv", ["prompting.py", "--live"])
    @patch.object(demo, "OpenAI")
    def test_failure_stops_without_printing_service_or_patch_content(self, client):
        create = client.return_value.__enter__.return_value.responses.create
        create.side_effect = [
            OpenAIError("private data"),
            response(update(diff="@@\n private data")),
        ]
        for reason in ("OpenAIError", "failed validation"):
            with self.assertRaisesRegex(SystemExit, reason) as error:
                demo.main()
            self.assertNotIn("private data", str(error.exception))
        self.assertEqual(create.call_count, 2)
