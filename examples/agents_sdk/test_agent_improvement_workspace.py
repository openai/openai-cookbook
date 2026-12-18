"""Check notebook setup and synthetic data without running a live agent."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

NOTEBOOK = Path(__file__).with_name("agent_improvement_loop.ipynb")


def run_setup():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    scope = {}
    with (
        patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
        patch("shutil.which", return_value="npx"),
        patch("openai.OpenAI"),
        redirect_stdout(StringIO()),
    ):
        for cell in cells:
            if cell["cell_type"] != "code":
                continue
            source = "".join(cell["source"])
            if source.startswith(("%%", "%pip")):
                continue
            # Execute only code from the checked-in notebook.
            exec(source, scope)  # noqa: S102
            if "dataset" in scope:
                break
    return scope


class ReplayTests(unittest.TestCase):
    folder = NOTEBOOK.parent / "agent_improvement"
    suite = [
        {"eval_id": "concentration", "source_trace_id": "demo-1"},
        {"eval_id": "audit-status", "source_trace_id": "demo-2"},
    ]

    def setUp(self):
        self.report = self.folder / "demo.json"
        self.results = json.loads(self.report.read_text())["results"]["results"]
        self.summarize = runpy.run_path(str(self.folder / "replay.py"))["promptfoo_summary"]

    def notebook_scope(self):
        notebook = json.loads(NOTEBOOK.read_text())
        cell, = ("".join(c["source"]) for c in notebook["cells"]
                 if "def write_promptfoo_artifacts(" in "".join(c["source"]))
        scope = {"PROJECT_ROOT": NOTEBOOK.resolve().parents[2]}
        exec("from __future__ import annotations\n" + cell, scope)
        gate, = ("".join(c["source"]) for c in notebook["cells"]
                 if "def run_promptfoo_feedback_eval_gate(" in "".join(c["source"]))
        exec("from __future__ import annotations\n" + gate.split("\neval_suite = prepare_suite")[0], scope)
        return scope

    def test_checks_ids_before_running_promptfoo(self):
        scope = self.notebook_scope()
        scope["write_promptfoo_artifacts"] = Mock(side_effect=AssertionError)
        first = dict(self.suite[0], eval_id=1)
        for bad in (" ", None, "1", 1, False):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                scope["run_promptfoo_feedback_eval_gate"](
                    [first, dict(self.suite[1], eval_id=bad)], []
                )
        scope["write_promptfoo_artifacts"].assert_not_called()

    def test_numeric_id_round_trips_through_notebook(self):
        scope = self.notebook_scope()
        scope["JUDGE_MODEL"] = "test"
        item = dict(self.suite[0], eval_id=1, title="Test", scoring_method="hybrid", rubric="Test")
        normalized, = scope["prepare_suite"]([item])
        trace = SimpleNamespace(trace_id="demo-1", question="Test", trace_label="Demo")
        case = scope["promptfoo_test_from_eval"](normalized, trace)
        self.assertEqual(case["metadata"]["eval_id"], "1")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            result = {
                "success": True,
                "testCase": case,
                "gradingResult": {"pass": True, "metadata": {"renderedGradingPrompt": "Test"}},
            }
            path.write_text(json.dumps({"results": {"outputs": [result]}}))
            self.assertEqual(self.summarize(path, [item])["passed"], 1)

    def test_notebook_replays_recorded_failure(self):
        scope = self.notebook_scope()
        report = scope["promptfoo_summary"](self.report, self.suite)
        self.assertEqual((report["total"], report["passed"], report["failed"]), (2, 1, 1))
        self.assertIn("ongoing", report["rows"][1]["explanation"])

    def test_invalid_rerun_clears_previous_grades_before_optimization(self):
        scope = self.notebook_scope()
        scope.update(gate_result={"passed": 1}, eval_suite=[])
        notebook = json.loads(NOTEBOOK.read_text())
        cells = ["".join(cell["source"]) for cell in notebook["cells"]]
        gate, = (text for text in cells if "def run_promptfoo_feedback_eval_gate(" in text)
        with self.assertRaisesRegex(ValueError, "at least one eval"):
            exec("from __future__ import annotations\n" + gate, scope)
        self.assertIsNone(scope["gate_result"])
        optimizer, = (text for text in cells if "halo_context = build_halo_context(" in text)
        guard = optimizer[optimizer.index("if gate_result is None:"):optimizer.index("halo_context = build_halo_context(")]
        with self.assertRaisesRegex(RuntimeError, "Complete the Promptfoo"):
            exec(guard, scope)

    def test_execution_error_is_not_a_failed_assertion(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            result = dict(self.results[1], failureReason=2, error="HTTP 429")
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "execution error"):
                self.summarize(path)
            result.update(failureReason=1, error="Failed assertion")
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_incomplete_rubric_is_not_an_agent_failure(self):
        result = self.results[1]
        result["failureReason"] = 1
        result["testCase"]["assert"] = [{"type": "llm-rubric"}]
        grade = result["gradingResult"]["componentResults"][0]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                self.summarize(path)
            grade["metadata"] = {"renderedGradingPrompt": "Synthetic rubric"}
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_each_rubric_needs_its_own_grade(self):
        result = self.results[1]
        result.update(failureReason=1, error="HTTP 429")
        result["testCase"]["assert"] = [
            {"type": "llm-rubric"}, {"type": "contains"}, {"type": "llm-rubric"}
        ]
        completed = {"pass": True, "metadata": {"renderedGradingPrompt": "Graded"}}
        literal = {"pass": True, "assertion": {"type": "contains"}}
        outage = {"pass": False, "reason": "HTTP 429"}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            for grades in (
                [completed, literal, {"metadata": completed["metadata"]}],
                [completed, literal, {**completed, "pass": None}],
                [completed, literal, {**completed, "pass": "false"}],
                [completed, literal, outage],
                [outage, literal, completed],
                [completed, literal],
                [completed, completed, outage],
            ):
                with self.subTest(grades=grades):
                    result["gradingResult"]["componentResults"] = grades
                    path.write_text(json.dumps({"results": {"results": [result]}}))
                    with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                        self.summarize(path)
            result["gradingResult"]["componentResults"] = [
                completed, literal, {**completed, "pass": False, "reason": "Missing citation"}
            ]
            result["error"] = "Missing citation"
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_aggregate_verdict_cannot_stand_in_for_one_of_several_checks(self):
        result = self.results[1]
        checks = [{"type": "llm-rubric"}, {"type": "contains"}]
        result["testCase"]["assert"] = checks
        aggregate = {"pass": False, "metadata": {"renderedGradingPrompt": "Aggregate"}}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            for partial in ({}, {"componentResults": []}, {"componentResults": [aggregate]}):
                result["gradingResult"] = {**aggregate, **partial}
                path.write_text(json.dumps({"results": {"results": [result]}}))
                with self.subTest(partial=partial), self.assertRaisesRegex(ValueError, "rubric grade"):
                    self.summarize(path)
            result["testCase"]["assert"] = checks[:1]
            result["gradingResult"] = aggregate
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_rubric_known_only_from_suite_or_component(self):
        result = self.results[1]
        result.update(failureReason=1, error="HTTP 429")
        component = result["gradingResult"]["componentResults"][0]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                self.summarize(path, [dict(self.suite[1], rubric="Test")])
            component["assertion"] = {"type": "llm-rubric"}
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                self.summarize(path)

    def test_failed_rerun_cannot_reuse_an_old_report(self):
        scope = self.notebook_scope()
        suite = [dict(i, title="Test", scoring_method="hybrid", rubric="Test") for i in self.suite]
        traces = [SimpleNamespace(trace_id=i["source_trace_id"], question="Q", trace_label="T")
                  for i in suite]
        with TemporaryDirectory() as temp, patch("subprocess.run") as run:
            scope.update(
                ARTIFACT_DIR=Path(temp), PROJECT_ROOT=Path(temp), PROMPTFOO_VERSION="test",
                JUDGE_MODEL="test", asdict=vars, os=os, sys=sys, json=json,
                subprocess=subprocess, tempfile=tempfile, Path=Path,
            )
            gate = scope["run_promptfoo_feedback_eval_gate"]

            def write_report(command, **kwargs):
                for result in self.results:
                    result["gradingResult"] = {
                        "pass": result["success"], "metadata": {"renderedGradingPrompt": "Test"}
                    }
                Path(command[-1]).write_text(json.dumps({"results": {"results": self.results}}))
                return SimpleNamespace(returncode=100, stdout="")

            run.side_effect = write_report
            first = gate(suite, traces)
            self.assertEqual(first["failed"], 1)
            run.side_effect = None
            for code in (0, 1):
                run.return_value = SimpleNamespace(returncode=code, stdout="")
                with self.assertRaisesRegex(RuntimeError, "did not complete"):
                    gate(suite, traces)
            self.assertTrue((Path(temp) / first["result_path"]).is_file())

    def test_alternate_export(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({"results": {"outputs": self.results}}))
            self.assertEqual(self.summarize(path), self.summarize(self.report))

    def test_rejects_incomplete_duplicate_mismatched_or_ambiguous_results(self):
        first, last = self.results
        wrong = dict(last, testCase=dict(last["testCase"], vars={"trace_id": "demo-1"}))
        for rows in ([], [first], [first, first], [first, wrong], [first, dict(last, success="false")]):
            with self.subTest(rows=rows), TemporaryDirectory() as temp:
                path = Path(temp) / "result.json"
                path.write_text(json.dumps({"results": {"results": rows}}))
                with self.assertRaises(ValueError):
                    self.summarize(path, self.suite)


class WorkspaceTests(unittest.TestCase):
    def test_rerun_keeps_previous_handoff_and_traces(self):
        with TemporaryDirectory() as temp, chdir(temp):
            Path("registry.yaml").touch()
            first = run_setup()
            handoff = first["ARTIFACT_DIR"] / "codex_handoff.md"
            handoff.write_text("review notes", encoding="utf-8")
            first["HALO_TRACE_PATH"].write_text("old trace", encoding="utf-8")
            second = run_setup()
            self.assertNotEqual(first["ARTIFACT_DIR"], second["ARTIFACT_DIR"])
            self.assertEqual(handoff.read_text(encoding="utf-8"), "review notes")
            self.assertTrue(first["HALO_TRACE_PATH"].is_file())
            self.assertFalse(second["HALO_TRACE_PATH"].exists())
            self.assertTrue(second["TRACE_DIR"].is_dir())

    def test_rebuilding_the_dataset_keeps_local_edits(self):
        with TemporaryDirectory() as temp, chdir(temp):
            scope = run_setup()
            original = scope["dataset"] / "overview.md"
            original.write_text("my edits", encoding="utf-8")
            fresh = scope["generate_acquisition_diligence_workspace"]()
            manifest = json.loads((fresh / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(original.read_text(encoding="utf-8"), "my edits")
            self.assertEqual(manifest["files"], sorted(scope["WORKSPACE_FILES"]))
            for name in manifest["files"]:
                self.assertTrue((fresh / name).is_file())


if __name__ == "__main__":
    unittest.main()
