import unittest
from contextlib import redirect_stdout
from datetime import date
from io import StringIO

from sample_report import markdown, report


class EvidenceTests(unittest.TestCase):
    today = date(2026, 12, 18)
    sample = dict(
        entry="examples/demo.py", stage="candidate", owner=None, models=[], tests=None,
        guide=None, source="examples/demo.py", dependencies=[], review_by=None,
    )

    def test_no_blanket_passes(self):
        row, = report([self.sample], self.today)
        checks = row["evidence"]
        self.assertEqual(len(checks), 10)
        self.assertEqual(list(checks.values()).count("manual"), 4)
        self.assertEqual(checks["Models and tests"], "missing")
        self.assertEqual(checks["Reproducibility"], "recorded")
        self.assertEqual(checks["Lifecycle"], "missing")
        self.assertNotIn("pass", checks.values())

    def test_due_today_is_current_and_overdue_is_visible(self):
        entries = [dict(self.sample, review_by=day) for day in ("2026-12-17", "2026-12-18")]
        rows = report(entries, self.today)
        output = StringIO()
        with redirect_stdout(output):
            markdown(rows, self.today)
        self.assertIn("| Lifecycle | 1 | 0 | 1 | 0 |", output.getvalue())
        self.assertIn("Lifecycle (overdue)", output.getvalue())
        self.assertIn("| Owner | 0 | 2 | 0 | 0 |", output.getvalue())
