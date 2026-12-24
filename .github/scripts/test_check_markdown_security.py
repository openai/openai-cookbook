"""Run with the same Ruff wheel as the notebook checks."""

import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import check_markdown_security as check


class MarkdownSecurityTests(unittest.TestCase):
    def test_mixed_languages_and_indented_blocks(self):
        source = (
            "    ```python\n"
            "\n"
            "1. Example\n\n"
            "   ~~~Python title=demo\n"
            "   answer = 42\n"
            "   ~~~\n"
            "```js\neval(data)\n```\n"
            "```py\nprint(answer)\n```\n"
        )
        self.assertEqual(
            list(check.snippets("guide.mdx", source)),
            [("line 5", "answer = 42\n"), ("line 11", "print(answer)\n")],
        )

    def test_list_margins_and_blank_lines(self):
        for newline in ("\n", "\r\n", "\r"):
            source = newline.join(
                [
                    "-   Setup",
                    "",
                    "    ~~~py",
                    "    import os",
                    "",
                    "\tos.system(x)",
                    "    ~~~",
                ]
            )
            with self.subTest(newline=newline):
                self.assertEqual(
                    list(check.snippets("guide.md", source)),
                    [("line 3", "import os\n\nos.system(x)\n")],
                )

    def test_notebook_markdown_only(self):
        source = "```python3\nexec(data)\n```"
        notebook = {
            "cells": [
                {"cell_type": "code", "source": source, "outputs": [{"text": source}]},
                {"cell_type": "raw", "source": source},
                {"cell_type": "markdown", "source": source.splitlines(keepends=True)},
                {"cell_type": "markdown", "source": source},
            ]
        }
        self.assertEqual(
            list(check.snippets("example.ipynb", json.dumps(notebook))),
            [("cell 3, line 1", "exec(data)\n"), ("cell 4, line 1", "exec(data)\n")],
        )

    def test_real_rules_and_safe_diagnostics(self):
        # Keep snippets separate. A local definition must not shadow a later builtin.
        docs = {
            "examples/one.md": "```py\ndef eval(x): return x\n```",
            "articles/guide\n##[warning]example.mdx": (
                "```python\nvalue =\n```\n\n"
                "```py3\neval(private_payload)  # noqa: S307\n```\n"
            ),
            "examples/test.py": "eval(text)",
        }
        output = io.StringIO()
        with (
            patch.object(check, "tracked", return_value=set(docs)),
            patch.object(
                check, "git", side_effect=lambda *args, **kwargs: docs[args[-1][5:]]
            ),
            redirect_stdout(output),
        ):
            self.assertEqual(check.scan("S307"), 1)
        self.assertIn(
            r'S307 in "articles/guide\n\u0023\u0023[warning]example.mdx", line 5',
            output.getvalue(),
        )
        self.assertNotIn("##[", output.getvalue())
        self.assertIn("invalid-syntax", output.getvalue())
        self.assertNotIn("private_payload", output.getvalue())

    @patch.object(check, "tracked", return_value={"examples/a.md"})
    @patch.object(check, "git", return_value="```python\nprint(42)\n```")
    def test_tool_failure_fails_the_check(self, *_):
        error = subprocess.CompletedProcess([], 2, stdout="")
        with patch.object(check.subprocess, "run", return_value=error):
            with self.assertRaises(subprocess.CalledProcessError):
                check.scan("S307")


if __name__ == "__main__":
    unittest.main()
