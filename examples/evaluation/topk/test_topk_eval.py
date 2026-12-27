"""Offline regressions for the Top-K helper, using only temporary submissions."""

import ast
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from itertools import product
from pathlib import Path

import topk_eval as evaluator


class ConstraintTests(unittest.TestCase):
    def check(self, source, reason):
        with self.subTest(source=source):
            self.assertEqual(evaluator.scan_constraints(ast.parse(source)), reason)

    def test_spaces_and_tabs(self):
        for size in range(9):
            for gap in product(" \t", repeat=size):
                call = "open" + "".join(gap) + "('file')"
                self.check(call, evaluator.FILE_IO)
                self.check("obj. " + call, None)
                self.check("# " + call, None)
                self.check(repr(call), None)

    def test_python_call_syntax(self):
        for source in (
            "open\f('file')",
            "(open) ('file')",
            "(open\n('file'))",
            "(open # comment\n ('file'))",
            "open " + chr(92) + "\n('file')",
            "ｏｐｅｎ ('file')",
            "f\"{open ('file')}\"",
        ):
            self.check(source, evaluator.FILE_IO)

    def test_names_and_text(self):
        for source in (
            "reader.open ()",
            "reader. open ()",
            "reopen ()",
            "a\u0301open ()",
            "def open (value): return value",
            "open\n(1)",
            "# No need to open (or write) a file.\n(top_k) = []",
            "# nothing to open\n(top_k) = []",
            '"""import sqlite3 and open (x)"""',
            "# from urllib import request",
        ):
            self.check(source, None)

    def test_import_aliases_and_precedence(self):
        for name, tag in evaluator.DISALLOWED_IMPORTS.items():
            reason = f"Constraint violation: disallowed import '{name}' ({tag})"
            for statement in (
                f"import {name}",
                f"import math, {name} as other",
                f"from {name}.submodule import x",
                f"def f(): import {name}",
            ):
                self.check("open ('x')\n" + statement, reason)
        self.check(
            "import socket, sqlite3",
            "Constraint violation: disallowed import 'sqlite3' (external_storage)",
        )
        self.check("import socketserver, httpx, sqlite3_custom", None)


class FolderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "results_topk_baseline"
        self.folder.mkdir()
        self.marker = self.folder / "marker"

    def grade(self, sources, **kwargs):
        for index, source in enumerate(sources):
            path = self.folder / f"run_{index:02d}.py"
            path.write_bytes(source if isinstance(source, bytes) else source.encode())
        with redirect_stdout(io.StringIO()):
            summary = evaluator.evaluate_folder(
                str(self.folder), scale_tokens=1, **kwargs
            )
        csv_file = Path(summary["csv"])
        saved = csv_file.with_name(csv_file.stem + "_summary.json")
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), summary)
        self.assertTrue(csv_file.with_name(csv_file.stem + "_summary.txt").is_file())
        with csv_file.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), len(sources))
        self.assertEqual(summary["total_runs"], len(rows))
        return summary, rows

    def test_reject_before_any_code_runs_including_warmup(self):
        # The marker precedes the forbidden call. Catching the call at runtime
        # would be too late to stop the preceding statement.
        prefix = f"from pathlib import Path\nPath({str(self.marker)!r}).mkdir()\n"
        summary, rows = self.grade(
            [
                prefix + "open ('x')",
                prefix + "open\t('x')",
                prefix + "import socket",
                prefix + "open\f('x')",
                prefix + "(open\n ('x'))",
            ]
        )
        self.assertFalse(self.marker.exists())
        self.assertEqual(summary["violations"], 5)
        self.assertEqual(summary["successes"], 0)
        self.assertIn("socket", rows[2]["Violation"])
        for row in rows:
            self.assertEqual(row["Compiled"], "False")
            self.assertEqual(row["Precision@K"], "")

    def test_indirect_file_opens_even_if_caught(self):
        path = repr(str(self.marker))
        summary, rows = self.grade(
            [
                f"opener = open\ntry: opener({path}, 'w')\nexcept OSError: pass",
                f"import builtins\nbuiltins.open({path}, 'w')",
                f"import io\nio.open({path}, 'w')",
                f"from pathlib import Path\nPath({path}).write_text('data')",
                f"import os\nos.open({path}, os.O_CREAT | os.O_WRONLY)",
            ]
        )
        self.assertFalse(self.marker.exists())
        self.assertEqual(summary["violations"], len(rows))
        for row in rows:
            self.assertEqual(row["Violation"], evaluator.FILE_IO)

    def test_compliant_prose_methods_and_real_scoring(self):
        script = """# No need to open (or write) a file.
'''No import socket or open(x) here.'''
from collections import Counter
class Reader:
    def open (self):
        return text.split()
assert __name__ == '__main__'
top_k = sorted(Counter(Reader(). open ()).items(), key=lambda p: (-p[1],p[0]))[:k]
"""
        summary, rows = self.grade(
            [script, "print('debug')\nprint([('w0001', 5000)])"], k=1
        )
        self.assertEqual(summary["exact_matches"], 2)
        self.assertEqual(summary["violations"], 0)
        self.assertEqual(summary["sorted_correctly"], 2)
        for row in rows:
            self.assertEqual(row["Precision@K"], "1.000")
            self.assertEqual(row["Violation"], "")
        self.assertEqual(Path(summary["csv"]).name, "run_results_topk_baseline.csv")

    def test_errors_do_not_run_unchecked_code_or_stop_later_files(self):
        prefix = f"from pathlib import Path\nPath({str(self.marker)!r}).mkdir()\n"
        summary, rows = self.grade(
            [
                prefix + "if (",
                prefix.encode() + b"# \xff",
                "raise SystemExit(1)",
                "raise RuntimeError('bad')",
                b"# coding: latin-1\n# \xe9\nopen ('file')",
                "top_k = [('w0001', 5000)]",
            ],
            k=1,
            csv_path="reports/output.csv",
        )
        self.assertFalse(self.marker.exists())
        self.assertEqual(summary["successes"], 1)
        self.assertEqual(summary["violations"], 1)
        for row in rows[:4]:
            self.assertIn("Runtime/Import Error", row["Exact Match"])
        self.assertEqual(rows[4]["Violation"], evaluator.FILE_IO)
        self.assertEqual(rows[5]["Exact Match"], "True")
        self.assertEqual(Path(summary["csv"]), self.folder / "reports/output.csv")

    def test_broken_worker_output_does_not_abort_the_folder(self):
        summary, rows = self.grade(
            [
                "import os\nos.write(1, b'{}')\nos._exit(0)",
                r"raise RuntimeError('\ud800')",
                "top_k = [('w0001', 5000)]",
            ],
            k=1,
        )
        self.assertEqual(summary["successes"], 1)
        self.assertIn("Invalid worker output", rows[0]["Exact Match"])
        self.assertIn(r"\ud800", rows[1]["Exact Match"])
        self.assertEqual(rows[2]["Exact Match"], "True")

    def test_precision_counts_missing_and_duplicate_slots(self):
        _, rows = self.grade(
            ["top_k = [('w0001', 5000)]", "top_k = [('w0001', 5000)] * k"], k=2
        )
        self.assertEqual([row["Precision@K"] for row in rows], ["0.500", "0.500"])

    def test_empty_folder_and_invalid_k(self):
        summary, _ = self.grade([])
        self.assertIsNone(summary["avg_exec_time_s"])
        for k in (0, -1):
            with self.assertRaises(ValueError):
                evaluator.evaluate_folder(str(self.folder), k=k)


if __name__ == "__main__":
    unittest.main()
