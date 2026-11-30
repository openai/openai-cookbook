import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from topk_eval import evaluate_folder


class EvaluateFolderTests(unittest.TestCase):
    def test_empty_folder_writes_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            output = io.StringIO()
            with redirect_stdout(output):
                summary = evaluate_folder(directory, k=1, scale_tokens=100)

            self.assertEqual(summary["total_runs"], 0)
            self.assertEqual(summary["successes"], 0)
            self.assertIsNone(summary["avg_exec_time_s"])
            csv_path = Path(summary["csv"])
            with csv_path.open(encoding="utf-8", newline="") as file:
                reader = csv.reader(file)
                self.assertEqual(next(reader)[0], "File Name")
                self.assertEqual(list(reader), [])

            summary_json = csv_path.with_name(csv_path.stem + "_summary.json")
            summary_text = csv_path.with_name(csv_path.stem + "_summary.txt")
            self.assertEqual(json.loads(summary_json.read_text()), summary)
            expected = "Compilation/Execution Success: 0/0 (N/A)"
            self.assertIn(expected, summary_text.read_text())
            self.assertIn(expected, output.getvalue())

    def test_nonempty_folder_reports_success_percentage(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "valid.py").write_text("top_k = []\n", encoding="utf-8")
            (folder / "invalid.py").write_text(
                "raise ValueError('test failure')\n", encoding="utf-8"
            )
            output = io.StringIO()

            with redirect_stdout(output):
                summary = evaluate_folder(directory, k=1, scale_tokens=100)

            self.assertEqual(summary["total_runs"], 2)
            self.assertEqual(summary["successes"], 1)
            csv_path = Path(summary["csv"])
            summary_text = csv_path.with_name(csv_path.stem + "_summary.txt")
            expected = "Compilation/Execution Success: 1/2 (50.00%)"
            self.assertIn(expected, summary_text.read_text())
            self.assertIn(expected, output.getvalue())
