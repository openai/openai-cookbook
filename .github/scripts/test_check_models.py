import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_models import counts, scan, tracked


class ShutdownWarningTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.example = Path(temp.name) / "example%0A.py"
        self.dates = Path(temp.name) / "dates.json"
        self.dates.write_text(json.dumps({
            "today": "2026-06-01", "soon": "2026-06-02",
            "boundary": "2026-07-01", "later": "2026-07-02",
        }), encoding="utf-8")

    def report(self, source, previous=None):
        self.example.write_text(source, encoding="utf-8")
        output = io.StringIO()
        name = str(self.example)
        with (
            patch("check_models.DATES", self.dates),
            patch("check_models.tracked", return_value={name}),
            patch("check_models.git", side_effect=[name + "\0", previous]),
            redirect_stdout(output),
        ):
            total = scan(previous is not None, date(2026, 6, 1))
        return total, output.getvalue()

    @patch.dict(os.environ, GITHUB_ACTIONS="false")
    def test_warning_window_excludes_shutdown_day_and_day_31(self):
        total, output = self.report('model="today"\nmodel="soon"\nmodel="boundary"\nmodel="later"')
        self.assertEqual(total, 1)
        self.assertIn("references today (1), shutdown 2026-06-01", output)
        self.assertIn("Warning: Model soon shuts down on 2026-06-02", output)
        self.assertIn("Warning: Model boundary shuts down on 2026-07-01", output)
        self.assertNotIn("later", output)

    @patch.dict(os.environ, GITHUB_ACTIONS="true")
    def test_only_new_references_warn_in_pull_requests(self):
        original = 'model="soon"\nmodel="today"\n'
        self.assertEqual(self.report(original, original), (0, ""))
        total, output = self.report(original + 'model="soon"', original)
        self.assertEqual(total, 0)
        self.assertEqual(len(output.splitlines()), 1)
        self.assertTrue(output.startswith("::warning::Model soon shuts down on 2026-06-02"))
        self.assertIn("example%250A.py", output)
        self.assertIn("(1)", output)

    def test_only_tracked_env_examples(self):
        names = ["examples/app/" + name for name in (
            ".env.example", ".env", ".env.local", "data.example", "other.env.example",
        )]
        with patch("check_models.git", return_value="\0".join(names) + "\0"):
            self.assertEqual(tracked("HEAD"), {names[0]})

    @patch.dict(os.environ, GITHUB_ACTIONS="false")
    def test_env_example_increases(self):
        self.example = self.example.with_name(".env.example")
        original = "OPENAI_TTS_MODEL=today\n"
        self.assertEqual(self.report(original, original), (0, ""))
        total, output = self.report(original + 'B_MODEL="soon"\nC_MODEL=today', original)
        self.assertEqual(total, 1)
        self.assertIn("references today (1)", output)
        self.assertIn("Warning: Model soon", output)


class ModelTests(unittest.TestCase):
    shutdown = date(2026, 7, 23)
    model = "gpt-5.1-codex-max"

    def scan(self, suffix, text, today=shutdown):
        return counts(suffix, text, {self.model: self.shutdown}, today)

    def test_exact_model_and_shutdown_day(self):
        code = """model="gpt-5.1-Codex-Max"
        MODEL_ID = 'gpt-5.1-codex-max-new'
        {"model": "gpt-5.1-codex-max"}
        ANALYSIS_MODEL = os.getenv("MY_MODEL", "gpt-5.1-codex-max")
        """
        self.assertEqual(self.scan(".py", code), {self.model: 3})
        self.assertFalse(self.scan(".py", code, self.shutdown - timedelta(days=1)))

    def test_typed_defaults_in_source_and_notebooks(self):
        code = f'def classify(text, model: str = "{self.model}"): pass'
        self.assertEqual(self.scan(".py", code), {self.model: 1})
        notebook = {"cells": [{"cell_type": "code", "source": [code]}]}
        self.assertEqual(self.scan(".ipynb", json.dumps(notebook)), {self.model: 1})
        self.assertFalse(self.scan(".py", code.replace(self.model, self.model + "-new")))

    def test_literal_env_settings_only(self):
        text = f"""OPENAI_TTS_MODEL={self.model}  # speech
        export MODEL_ID = '{self.model}'
        MODEL_NAME="{self.model.upper()}"# comment
        # MODEL="{self.model}"
        OTHER={self.model}
        MODEL_PATH={self.model}
        MODEL={self.model}-new
        MODEL={self.model}#suffix
        MODEL='{self.model}"
        MODEL=${{MY_MODEL:-{self.model}}}
        """
        self.assertEqual(self.scan(".env.example", text.replace("\n", "\r\n")), {self.model: 3})

    def test_env_fallbacks_in_calls_and_assignments(self):
        call = f'os.getenv("OPENAI_TTS_MODEL", "{self.model}")'
        option = f'parser.add_argument("--model", default={call})'
        lookup = f"return os.environ.get(\n'MODEL_ID', '{self.model}',\n)"
        keyword = f'key="OPENAI_TTS_MODEL", default="{self.model}"'
        for code in (
            option, lookup, f"model = {call}",
            f"os.getenv({keyword})", f"os.environ.get({keyword})",
        ):
            with self.subTest(code=code):
                self.assertEqual(self.scan(".py", code), {self.model: 1})
        self.assertEqual(self.scan(".md", f"~~~python\n{call}\n~~~"), {self.model: 1})
        self.assertEqual(self.scan(".py", f"model = {call}\nreturn {call}"), {self.model: 2})
        self.assertFalse(self.scan(".py", call[:-1] + ' + "-new")'))
        self.assertFalse(self.scan(".py", call.replace("OPENAI_TTS_MODEL", "SOME_LABEL")))
        self.assertFalse(self.scan(".py", call.replace(self.model, self.model + "-new")))

    def test_notebook_ignores_outputs_and_prose(self):
        code = f'model="{self.model}"'
        notebook = {"cells": [
            {"cell_type": "code", "source": [code], "outputs": [code]},
            {"cell_type": "markdown", "source": f"{code}\n```python\n{code}\n```"},
            {"cell_type": "raw", "source": code},
        ]}
        self.assertEqual(self.scan(".ipynb", json.dumps(notebook)), {self.model: 2})
        self.assertFalse(self.scan(".md", f"Historical example {code}"))

    def test_indented_literal_does_not_hide_the_next_fence(self):
        for indent in ("    ", "\t", "  \t"):
            with self.subTest(indent=indent):
                text = f'{indent}~~~\n\n```python\nmodel="{self.model}"\n```'
                self.assertEqual(self.scan(".md", text), {self.model: 1})

    def test_indented_literal_does_not_close_a_fence(self):
        text = f'   ~~~python\n    ~~~\nmodel="{self.model}"\n~~~'
        self.assertEqual(self.scan(".mdx", text), {self.model: 1})

    def test_list_marker_alone_or_with_wrapped_text(self):
        for prefix in ("1.\n", "-\n", "1. Try\nthis setup.\n\n"):
            with self.subTest(prefix=prefix):
                text = prefix + f'    ~~~python\n    model="{self.model}"\n    ~~~'
                self.assertEqual(self.scan(".md", text), {self.model: 1})

    def test_only_increases_count(self):
        code = f'model="{self.model}"\n'
        old = self.scan(".py", code)
        new = self.scan(".py", code * 2)
        self.assertEqual(new - old, {self.model: 1})
        self.assertFalse(old - new)
