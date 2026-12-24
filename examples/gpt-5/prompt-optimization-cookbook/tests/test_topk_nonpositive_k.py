import csv
import io
import runpy
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "topk_eval.py"
evaluate_folder = runpy.run_path(str(SCRIPT))["evaluate_folder"]


class TopKEvaluationTests(unittest.TestCase):
    def test_nonpositive_k_and_positive_control(self):
        count_tokens = (
            "from collections import Counter\n"
            "top_k = sorted(Counter(text.split()).items(), "
            "key=lambda item: (-item[1], item[0]))[:k]\n"
        )
        cases = (
            (-1, "top_k = []", (1, 1, "0.000")),
            (0, "top_k = []", (1, 1, "0.000")),
            (-1, "top_k = [('w0001', 5000), ('w0002', 3535)]", (0, 0, "0.000")),
            (3, count_tokens, (1, 1, "1.000")),
        )
        for k, submission, expected in cases:
            with self.subTest(k=k, submission=submission), tempfile.TemporaryDirectory() as folder:
                Path(folder, "submission.py").write_text(submission, encoding="utf-8")
                with redirect_stdout(io.StringIO()):
                    summary = evaluate_folder(folder, k=k, scale_tokens=100)
                self.assertEqual(summary["successes"], 1)
                with Path(summary["csv"]).open(encoding="utf-8", newline="") as report:
                    (row,) = csv.DictReader(report)
                actual = (summary["exact_matches"], summary["sorted_correctly"], row["Precision@K"])
                self.assertEqual(actual, expected)
