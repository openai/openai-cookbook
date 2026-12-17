"""Offline checks for Promptfoo report freshness in the agent improvement notebook."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

NOTEBOOK = Path(__file__).resolve().parents[1] / "agent_improvement_loop.ipynb"


@dataclass
class TraceRecord:
    trace_id: str = "trace-test"
    trace_label: str = "test trace"
    question: str = "Test question"
    answer: str = "Test answer"


class PromptfooGateTests(unittest.TestCase):
    def setUp(self):
        self.cells = {
            cell["id"]: "".join(cell["source"])
            for cell in json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
        }
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.trace = TraceRecord()
        self.suite = [
            {
                "eval_id": "grounded-answer",
                "title": "Grounded answer",
                "source_trace_id": self.trace.trace_id,
                "scoring_method": "hybrid",
                "rubric": "Uses supplied evidence.",
            }
        ]
        self.ns = dict(
            PROJECT_ROOT=self.root,
            ARTIFACT_DIR=self.root / "artifacts",
            PROMPTFOO_VERSION="0.121.9",
            JUDGE_MODEL="unused",
            asdict=asdict,
            display=lambda _: None,
            Markdown=str,
            markdown_table=lambda *_: "",
            format_duration=str,
            json=json,
            os=os,
            Path=Path,
            shutil=shutil,
            subprocess=SimpleNamespace(PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT),
            sys=sys,
            tempfile=tempfile,
            time=time,
            eval_suite=self.suite,
            traces=[self.trace],
        )
        for cell_id in ("promptfoo-build", "halo-context"):
            exec(self.cells[cell_id], self.ns)

    def run_cell(self, *, exit_code, report):
        def fake_run(command, **kwargs):
            self.assertFalse(kwargs["check"])
            output = Path(command[command.index("-o") + 1])
            if report is not None:
                output.write_text(report, encoding="utf-8")
            return SimpleNamespace(returncode=exit_code, stdout="local Promptfoo fixture")

        self.ns["subprocess"].run = fake_run
        with redirect_stdout(io.StringIO()):
            exec(self.cells["promptfoo-run"], self.ns)
        return self.ns["gate_result"]

    def report(self, passed):
        return json.dumps({"results": {"results": [{"success": passed}]}})

    def test_failed_rerun_cannot_reuse_previous_result(self):
        good = self.run_cell(exit_code=0, report=self.report(True))
        old_path = self.root / good["result_path"]
        self.assertEqual(good["passed"], 1)
        with self.assertRaisesRegex(RuntimeError, "did not write results"):
            self.run_cell(exit_code=1, report=None)
        self.assertIsNone(self.ns["gate_result"])
        self.assertEqual(old_path.read_text(encoding="utf-8"), self.report(True))
        self.assertEqual(list(old_path.parent.parent.glob("run-*")), [old_path.parent])
        with self.assertRaisesRegex(RuntimeError, "current report"):
            self.ns["build_halo_context"]([], [], [], [], self.ns["gate_result"], None)

    def test_assertion_failure_is_a_fresh_result(self):
        good = self.run_cell(exit_code=0, report=self.report(True))
        failed = self.run_cell(exit_code=100, report=self.report(False))
        self.assertEqual((failed["returncode"], failed["failed"]), (100, 1))
        self.assertNotEqual(failed["result_path"], good["result_path"])
        self.assertTrue((self.root / good["result_path"]).is_file())
        self.assertTrue((self.root / failed["result_path"]).is_file())

    def test_partial_report_is_discarded(self):
        self.run_cell(exit_code=0, report=self.report(True))
        with self.assertRaises(json.JSONDecodeError):
            self.run_cell(exit_code=1, report="{")
        self.assertIsNone(self.ns["gate_result"])
        reports = self.root.glob("artifacts/promptfoo/run-*/promptfoo_results.json")
        self.assertEqual(len(list(reports)), 1)
