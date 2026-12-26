import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_models import API_SHUTDOWNS, counts, scan, tracked


class ShutdownWarningTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.example = Path(temp.name) / "example%0A.py"
        self.dates = Path(temp.name) / "dates.json"
        self.dates.write_text(
            json.dumps(
                {
                    "today": "2026-06-01",
                    "soon": "2026-06-02",
                    "boundary": "2026-07-01",
                    "later": "2026-07-02",
                }
            ),
            encoding="utf-8",
        )

    def report(self, source, previous=None, all_upcoming=False):
        self.example.write_text(source, encoding="utf-8")
        output = io.StringIO()
        name = str(self.example)
        with (
            patch("check_models.DATES", self.dates),
            patch("check_models.tracked", return_value={name}),
            patch("check_models.git", side_effect=[name + "\0", previous]),
            redirect_stdout(output),
        ):
            total = scan(previous is not None, date(2026, 6, 1), all_upcoming)
        return total, output.getvalue()

    @patch.dict(os.environ, GITHUB_ACTIONS="false")
    def test_warning_window_excludes_shutdown_day_and_day_31(self):
        total, output = self.report(
            'model="today"\nmodel="soon"\nmodel="boundary"\nmodel="later"'
        )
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
        self.assertTrue(
            output.startswith("::warning::Model soon shuts down on 2026-06-02")
        )
        self.assertIn("example%250A.py", output)
        self.assertIn("(1)", output)

    def test_changed_markdown_with_crlf_parent(self):
        block = '```python\nmodel="today"\n```\n'
        # git show preserves CRLF while Path.read_text() normalizes the checkout.
        previous = block.replace("\n", "\r\n")
        for suffix in (".md", ".mdx"):
            with self.subTest(suffix=suffix):
                self.example = self.example.with_suffix(suffix)
                prose_edit = block + 'Previously model="today".'
                self.assertEqual(self.report(prose_edit, previous), (0, ""))
                total, _ = self.report(block + block, previous)
                self.assertEqual(total, 1)

    def test_crlf_notebook_fences_exclude_prose(self):
        self.example = self.example.with_suffix(".ipynb")
        for fence in ("```", "````", "~~~"):
            text = (
                f'{fence}python\r\nmodel="today"\r\n{fence}\r\nPreviously model="soon".'
            )
            for source in (text, text.splitlines(keepends=True)):
                with self.subTest(fence=fence, source_type=type(source).__name__):
                    cell = {"cell_type": "markdown", "source": source}
                    total, output = self.report(json.dumps({"cells": [cell]}))
                    self.assertEqual(total, 1)
                    self.assertNotIn("soon", output)

    @patch.dict(os.environ, GITHUB_ACTIONS="true")
    def test_later_shutdowns_are_informational(self):
        total, output = self.report(
            'model="later"\nclient.beta.threads.create()', all_upcoming=True
        )
        self.assertEqual(total, 0)
        self.assertIn("Upcoming: Model later shuts down on 2026-07-02", output)
        self.assertIn("Upcoming: API /v1/threads shuts down on 2026-08-26", output)
        self.assertNotIn("::warning::", output)

    def test_only_tracked_env_examples(self):
        names = [
            "examples/app/" + name
            for name in (
                ".env.example",
                ".env",
                ".env.local",
                "data.example",
                "other.env.example",
            )
        ]
        with patch("check_models.git", return_value="\0".join(names) + "\0"):
            self.assertEqual(tracked("HEAD"), {names[0]})

    @patch.dict(os.environ, GITHUB_ACTIONS="false")
    def test_env_example_increases(self):
        self.example = self.example.with_name(".env.example")
        original = "OPENAI_TTS_MODEL=today\n"
        self.assertEqual(self.report(original, original), (0, ""))
        total, output = self.report(
            original + 'B_MODEL="soon"\nC_MODEL=today', original
        )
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
        self.assertFalse(
            self.scan(".py", code.replace(self.model, self.model + "-new"))
        )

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
        self.assertEqual(
            self.scan(".env.example", text.replace("\n", "\r\n")), {self.model: 3}
        )

    def test_env_fallbacks_in_calls_and_assignments(self):
        call = f'os.getenv("OPENAI_TTS_MODEL", "{self.model}")'
        option = f'parser.add_argument("--model", default={call})'
        lookup = f"return os.environ.get(\n'MODEL_ID', '{self.model}',\n)"
        keyword = f'key="OPENAI_TTS_MODEL", default="{self.model}"'
        for code in (
            option,
            lookup,
            f"model = {call}",
            f"os.getenv({keyword})",
            f"os.environ.get({keyword})",
        ):
            with self.subTest(code=code):
                self.assertEqual(self.scan(".py", code), {self.model: 1})
        self.assertEqual(self.scan(".md", f"~~~python\n{call}\n~~~"), {self.model: 1})
        self.assertEqual(
            self.scan(".py", f"model = {call}\nreturn {call}"), {self.model: 2}
        )
        self.assertFalse(self.scan(".py", call[:-1] + ' + "-new")'))
        self.assertFalse(
            self.scan(".py", call.replace("OPENAI_TTS_MODEL", "SOME_LABEL"))
        )
        self.assertFalse(
            self.scan(".py", call.replace(self.model, self.model + "-new"))
        )

    def test_notebook_ignores_outputs_and_prose(self):
        code = f'model="{self.model}"'
        notebook = {
            "cells": [
                {"cell_type": "code", "source": [code], "outputs": [code]},
                {"cell_type": "markdown", "source": f"{code}\n```python\n{code}\n```"},
                {"cell_type": "raw", "source": code},
            ]
        }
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

    def test_python_indirect_defaults(self):
        for code in (
            f'BACKEND = "{self.model}"\nclient.responses.create(model=BACKEND)',
            f'EVALUATOR: str = "{self.model}"\nos.getenv("JUDGE_MODEL", EVALUATOR)',
            f'parser.add_argument("-m", "--judge-model", type=str, default="{self.model}")',
            f'model = os.environ.get("OVERRIDE") or "{self.model}"',
            f'return os.getenv("MODEL") or "{self.model}"',
            f'config.get("model_id", "{self.model}")',
            f'def run(text, *, model: str | None = "{self.model}"): pass',
            f'params["model"] = "{self.model}"',
            f'DEFAULT_MODEL = "{self.model}"\nclient.responses.create(model=DEFAULT_MODEL)',
        ):
            with self.subTest(code=code):
                self.assertEqual(self.scan(".py", code), {self.model: 1})
        notebook = {"cells": [{"cell_type": "code", "source": code}]}
        self.assertEqual(self.scan(".ipynb", json.dumps(notebook)), {self.model: 1})

    def test_aliases_and_conditional_defaults(self):
        for code in (
            f'X = "{self.model}"\nY = X\nclient.responses.create(model=Y)',
            f'model = "{self.model}" if fast else "other"',
            f'model = "other" if fast else "{self.model}"',
            f'model = os.getenv("OVERRIDE", "{self.model}").strip()',
            f'X = "{self.model}"\nY = X if active else X\nmodel = Y',
        ):
            with self.subTest(code=code):
                self.assertEqual(self.scan(".py", code), {self.model: 1})
        self.assertFalse(self.scan(".py", "X = Y\nY = X\nmodel = Y"))
        self.assertFalse(self.scan(".py", f'model = "{self.model}".strip("x")'))

    def test_python_ignores_comments_prose_dynamic_and_ambiguous_values(self):
        code = f'''# model="{self.model}"
note = 'model="{self.model}"'
arg = 1  # model="{self.model}"
model = "{self.model}" + "-new"
parser.add_argument("--title", default="{self.model}")
CHOICE = "{self.model}"
CHOICE = "other"
client.responses.create(model=CHOICE)
'''
        self.assertFalse(self.scan(".py", code))

    def test_js_env_fallbacks(self):
        for operator in ("||", "??"):
            code = f'const label = process.env.OPENAI_MODEL {operator} "{self.model}";'
            self.assertEqual(self.scan(".mjs", code), {self.model: 1})
            self.assertFalse(self.scan(".js", "// " + code))
            self.assertFalse(self.scan(".ts", code.replace("OPENAI_MODEL", "TITLE")))

    def test_js_comments_and_prose(self):
        code = f"""const message = 'model="{self.model}"';
const url = "https://api.openai.com"; // model="{self.model}"
/* model="{self.model}" */
const config = {{"model": "{self.model}"}};
"""
        self.assertEqual(self.scan(".js", code), {self.model: 1})

    def test_javascript_fences_ignore_inline_comments(self):
        for language in ("js", "javascript", "ts", "typescript", "jsx", "tsx"):
            source = f'~~~{language}\nconst n=1; // model="{self.model}"\n~~~'
            self.assertFalse(self.scan(".md", source))
            notebook = {"cells": [{"cell_type": "markdown", "source": source}]}
            self.assertFalse(self.scan(".ipynb", json.dumps(notebook)))
            self.assertEqual(
                self.scan(".mdx", source.replace("// ", "")), {self.model: 1}
            )

    def test_config_settings(self):
        cases = {
            ".toml": f'[grading]\njudge_model = "{self.model}" # grading\n',
            ".yaml": f"config:\n  agent:\n    model: {self.model}\n# model: {self.model}",
            ".yml": f'- model_id: "{self.model}"\n  model_path: {self.model}',
            ".json": json.dumps(
                {
                    "agents": [{"model": self.model}],
                    "description": f"model='{self.model}'",
                }
            ),
        }
        for suffix, contents in cases.items():
            with self.subTest(suffix=suffix):
                self.assertEqual(self.scan(suffix, contents), {self.model: 1})

    def test_multiline_config_prose_is_not_a_setting(self):
        yaml = f"description: |\n  model: {self.model}\nmodel: {self.model}#suffix"
        self.assertFalse(self.scan(".yaml", yaml))
        toml = f'description = """\n  model = "{self.model}"\n"""'
        self.assertFalse(self.scan(".toml", toml))

    def test_config_paths_skip_data_and_outputs(self):
        included = [
            "settings.json",
            "app.config.json",
            "sim_cs_refund.json",
            "context.example.json",
            "config.toml",
            "environment.yaml",
            "app.yml",
            "app.cjs",
            "app.mjs",
        ]
        excluded = [
            "package-lock.json",
            "results.json",
            "trace.json",
            "recordings.json",
        ]
        paths = ["examples/app/" + name for name in included + excluded]
        with patch("check_models.git", return_value="\0".join(paths) + "\0"):
            self.assertEqual(tracked("HEAD"), set(paths[: len(included)]))


class ApiTests(unittest.TestCase):
    def scan(self, suffix, code, today=date(2026, 12, 24)):
        dates = {key: date.fromisoformat(day) for key, day in API_SHUTDOWNS.items()}
        return counts(suffix, code, dates, today)

    def test_sdk_and_http_calls_with_nested_resources(self):
        cases = [
            (".py", "client.beta.threads.runs.create()", "/v1/threads"),
            (".py", "openai_client.beta.assistants.list()", "/v1/assistants"),
            (".py", "client.fine_tuning.jobs.list()", "/v1/fine_tuning/jobs"),
            (".js", "await openai.fineTuning.jobs.create({})", "/v1/fine_tuning/jobs"),
            (".ts", "client.evals.runs.list()", "/v1/evals"),
            (
                ".md",
                "```sh\ncurl https://api.openai.com/v1/videos/id\n```",
                "/v1/videos",
            ),
            (".py", 'requests.get("/v1/prompts?limit=1")', "/v1/prompts"),
        ]
        for suffix, code, path in cases:
            with self.subTest(code=code):
                self.assertEqual(self.scan(suffix, code), {path: 1})

    def test_supported_calls_and_unrelated_lookalikes(self):
        code = """# client.beta.assistants.create()
client.responses.create()
client.chat.completions.create()
client.audio.transcriptions.create()
client.realtime.translations.create()
client.beta.threads_archive.list()
client.get("https://example.org/v1/assistants")
client.get("/v1/assistants-old")
note = "/v1/threads is retired"
"""
        self.assertFalse(self.scan(".py", code))
        self.assertFalse(self.scan(".md", "Migrate from /v1/assistants"))

    def test_endpoint_text_in_prose_or_model_fields(self):
        self.assertFalse(self.scan(".js", 'const note = "/v1/threads is retired";'))
        self.assertFalse(self.scan(".py", 'model = "/v1/threads"'))
        self.assertFalse(self.scan(".js", 'const model = "/v1/threads";'))
        self.assertEqual(self.scan(".js", 'fetch("/v1/threads")'), {"/v1/threads": 1})
        self.assertFalse(self.scan(".json", '{"model": "/v1/threads"}'))

    def test_audio_translation_shutdown_boundary(self):
        code = "client.audio.translations.create()"
        self.assertFalse(self.scan(".py", code, date(2027, 2, 25)))
        self.assertEqual(
            self.scan(".py", code, date(2027, 2, 26)), {"/v1/audio/translations": 1}
        )
