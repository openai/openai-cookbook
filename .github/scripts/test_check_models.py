import json
import unittest
from datetime import date, timedelta

from check_models import counts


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

    def test_notebook_ignores_outputs_and_prose(self):
        code = f'model="{self.model}"'
        notebook = {"cells": [
            {"cell_type": "code", "source": [code], "outputs": [code]},
            {"cell_type": "markdown", "source": f"{code}\n```python\n{code}\n```"},
            {"cell_type": "raw", "source": code},
        ]}
        self.assertEqual(self.scan(".ipynb", json.dumps(notebook)), {self.model: 2})
        self.assertFalse(self.scan(".md", f"Historical example {code}"))

    def test_crlf_markdown_fences(self):
        code = f'model="{self.model}"'
        text = f"```python\r\n{code}\r\n```\r\nHistorical example {code}"
        self.assertEqual(self.scan(".md", text), {self.model: 1})
        cell = {"cell_type": "markdown", "source": text.splitlines(keepends=True)}
        notebook = {"cells": [cell]}
        self.assertEqual(self.scan(".ipynb", json.dumps(notebook)), {self.model: 1})

    def test_only_increases_count(self):
        code = f'model="{self.model}"\n'
        old = self.scan(".py", code)
        new = self.scan(".py", code * 2)
        self.assertEqual(new - old, {self.model: 1})
        self.assertFalse(old - new)
