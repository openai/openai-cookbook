"""Exercise the repair loop without executing Codex or generated notebooks."""

import io
import json
import os
import unittest
from contextlib import chdir, redirect_stdout
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
NOTEBOOK = ROOT / "Build_iterative_repair_loops_with_Codex.ipynb"
CLI = "tools with spaces/codex"


def fake_command(args, **kwargs):
    if args[0] == "jupyter":
        return CompletedProcess(args, 0, "", "")
    if args[0] != CLI:
        raise AssertionError(args)
    answer = Path(args[args.index("--output-last-message") + 1])
    schema = Path(args[args.index("--output-schema") + 1])
    fields = json.loads(schema.read_text(encoding="utf-8"))["properties"]
    if "findings" in fields:
        result = {"findings": []}
    elif "changes_made" in fields:
        # A model's reported path must never select what the runner executes.
        result = {"updated_artifact_path": "/wrong/path.ipynb"}
    else:
        names = ["api_modernization", "setup_reproducibility", "artifact_integrity"]
        result = {
            "cases": [{"name": name, "passed": True} for name in names],
            "overall_passed": True,
            "remaining_delta": [],
        }
    answer.write_text(json.dumps(result), encoding="utf-8")
    return CompletedProcess(args, 0, "", "")


def run_loop():
    scope = {}
    with (
        chdir(ROOT),
        patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "test",
                "CODEX_API_KEY": "test-cli",
                "RUN_CODEX_REPAIRS": "1",
                "REPAIR_MODEL": "test-model",
            },
        ),
        patch("shutil.which", return_value=CLI),
        patch("subprocess.run", side_effect=fake_command) as run,
        redirect_stdout(io.StringIO()),
    ):
        for cell in json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]:
            if cell["cell_type"] == "code":
                # Execute only the checked-in orchestration cells.
                exec("".join(cell["source"]), scope)  # noqa: S102
    return scope, run


class RepairTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="repair tests ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, {"CODEX_REPAIR_RUNS_DIR": temp.name}))

    def test_repair_only_unfinished_cases(self):
        scope, run = run_loop()
        self.assertEqual(
            [
                sum(row["validation"]["passed"] for row in results.values())
                for results in scope["history"].values()
            ],
            [1, 2, 3],
        )
        executions = [
            call for call in run.call_args_list if call.args[0][0] == "jupyter"
        ]
        self.assertEqual(len(executions), 6)
        for call in run.call_args_list:
            env = call.kwargs["env"]
            self.assertNotIn("OPENAI_API_KEY", env)
            if call.args[0][0] == CLI:
                self.assertEqual(env["CODEX_API_KEY"], "test-cli")
            else:
                self.assertNotIn("CODEX_API_KEY", env)
        for call in executions:
            self.assertEqual(call.args[0][-1], "updated.ipynb")
            self.assertIn("--ExecutePreprocessor.force_raise_errors=True", call.args[0])
            self.assertTrue(call.kwargs["cwd"].is_relative_to(self.root.resolve()))
            self.assertTrue((call.kwargs["cwd"] / "record.json").is_file())

    def test_helper_preserves_walkthrough_artifacts(self):
        scope, _ = run_loop()
        first = next(iter(scope["history"][1].values()))
        original = Path(first["repair"]["updated_artifact_path"])
        original.write_text("saved edits", encoding="utf-8")
        with (
            patch("subprocess.run", side_effect=fake_command),
            redirect_stdout(io.StringIO()),
        ):
            fresh = scope["repair_until_done"](max_iterations=1)
        self.assertEqual(original.read_text(encoding="utf-8"), "saved edits")
        for item in fresh[1].values():
            path = Path(item["repair"]["updated_artifact_path"])
            self.assertFalse(path.is_relative_to(scope["RUNS_DIR"]))
            self.assertTrue(path.is_file())

    def test_no_code_or_skipped_code_cannot_pass_validation(self):
        scope, _ = run_loop()
        path = self.root / "example.ipynb"
        skip = {
            "cell_type": "code",
            "source": ["print(42)"],
            "metadata": {"tags": ["skip-execution"]},
        }
        for cells in ([], [skip]):
            path.write_text(json.dumps({"cells": cells}), encoding="utf-8")
            with self.subTest(cells=cells), patch("subprocess.run") as run:
                result = scope["execute_notebook"](path)
                self.assertEqual(result["status"], "failed")
                run.assert_not_called()

    def test_missing_reply_cannot_reuse_a_stale_answer(self):
        scope, _ = run_loop()
        (self.root / "answer.json").write_text('{"findings":[]}', encoding="utf-8")
        with (
            patch("subprocess.run", return_value=CompletedProcess([], 0, "", "")),
            self.assertRaisesRegex(RuntimeError, "no answer"),
        ):
            scope["run_codex_json"]("review", scope["review_schema"], self.root)

    def test_outstanding_repairs_prevent_an_early_pass(self):
        scope, _ = run_loop()
        path = scope["NOTEBOOKS"][0]
        judgment = {
            "overall_passed": True,
            "cases": [dict(case, passed=True) for case in scope["VALIDATION_CASES"]],
            "remaining_delta": ["Fix setup instructions."],
        }
        with (
            patch.dict(scope, {"run_codex_json": Mock(return_value=judgment)}),
            patch("subprocess.run", side_effect=fake_command),
        ):
            result = scope["evaluate_notebook"](path, path, self.root, 3)
        self.assertFalse(result["passed"])
        self.assertEqual(result["remaining_delta"], judgment["remaining_delta"])

    def test_incomplete_or_contradictory_judgments_fail(self):
        scope, _ = run_loop()
        path = ROOT / scope["NOTEBOOKS"][0]
        cases = [
            dict(case, passed=True, feedback="retry")
            for case in scope["VALIDATION_CASES"]
        ]
        for results in (
            [],
            cases[1:] + [cases[1]],
            [dict(cases[0], passed=False), *cases[1:]],
        ):
            judgment = {"overall_passed": True, "cases": results, "remaining_delta": []}
            with (
                self.subTest(results=results),
                patch.dict(scope, {"run_codex_json": Mock(return_value=judgment)}),
                patch("subprocess.run", side_effect=fake_command),
            ):
                result = scope["evaluate_notebook"](path, path, self.root, 3)
                self.assertFalse(result["passed"])
                self.assertTrue(result["remaining_delta"])


if __name__ == "__main__":
    unittest.main()
