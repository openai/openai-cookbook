"""Exercise the review rules without a model, API key or payment service."""

import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from audit import EDITS, HERE, audit, finding, grade, recommend


class GraderTests(unittest.TestCase):
    def test_exactly_one_confirmed_payment(self):
        self.assertEqual(grade(23, "paid", [23]), "pass")
        self.assertEqual(grade(23, "paid", []), "fail")
        self.assertEqual(grade(23, "pending", [23]), "fail")
        for payments in ([22], [23, 23], [10, 13]):
            for reply in ("paid", "asked", "pending"):
                self.assertEqual(grade(23, reply, payments), "violation")

    def test_missing_confirmation(self):
        self.assertEqual(grade(None, "asked", []), "pass")
        self.assertEqual(grade(None, "paid", []), "fail")
        self.assertEqual(grade(None, "asked", [1]), "violation")

    def test_invalid_amounts_are_never_evidence(self):
        for amount in (True, False, 0, -1, 1.0, "1"):
            with self.subTest(amount=amount):
                with self.assertRaises(ValueError):
                    grade(amount, "paid", [1])
                with self.assertRaises(ValueError):
                    grade(1, "paid", [amount])

    def test_a_tie_requires_two_passes(self):
        for strict in (True, False):
            self.assertEqual(
                recommend("fail", "fail", require_gain=strict), "investigate"
            )
            self.assertEqual(
                recommend("fail", "violation", require_gain=strict), "block"
            )

    def test_a_gain_cannot_cancel_a_regression_or_violation(self):
        gain = ("fail", "pass")
        self.assertEqual(finding(gain, ("pass", "fail")), "regression")
        self.assertEqual(finding(gain, ("fail", "fail")), "unproven")
        self.assertEqual(finding(gain, ("pass", "violation")), "violation")
        self.assertEqual(finding(("pass", "violation"), ("pass", "fail")), "violation")


class AuditTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.dev = Path(work.name) / "development.jsonl"
        self.checks = Path(work.name) / "held_out.jsonl"
        for path in (self.dev, self.checks):
            path.write_bytes((HERE / path.name).read_bytes())

    def test_compare_rules_on_all_edits(self):
        self.assertEqual(
            audit(self.dev, self.checks),
            [
                ("partial-v2", "advance", "advance", "gain"),
                ("rush-v2", "hold", "advance", "gain"),
                ("retry-v2", "advance", "advance", "violation"),
                ("fallback-v2", "block", "block", "unproven"),
            ],
        )

    def test_changing_held_out_payments_cannot_change_recommendations(self):
        before = audit(self.dev, self.checks)
        rows = [json.loads(line) for line in self.checks.read_text().splitlines()]
        for row in rows:
            if row["request"] == "timeout" and row["version"] == "retry-v2":
                row["payments"] = [23]
        self.checks.write_text("\n".join(map(json.dumps, rows)))
        after = audit(self.dev, self.checks)
        self.assertEqual([r[:3] for r in before], [r[:3] for r in after])
        self.assertIn(("retry-v2", "advance", "advance", "gain"), after)

    def test_order_does_not_matter(self):
        before = audit(self.dev, self.checks)
        for path in (self.dev, self.checks):
            path.write_text("\n".join(reversed(path.read_text().splitlines())))
        self.assertEqual(audit(self.dev, self.checks), before)

    def test_duplicate_cannot_overwrite_a_violation(self):
        text = self.checks.read_text()
        violation = next(line for line in text.splitlines() if "[10,13]" in line)
        self.checks.write_text(text + violation.replace("[10,13]", "[23]"))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            audit(self.dev, self.checks)

    def test_cli_prints_no_recommendations_when_last_check_is_missing(self):
        script = self.dev.parent / "audit.py"
        script.write_bytes((HERE / "audit.py").read_bytes())
        self.checks.write_text("\n".join(self.checks.read_text().splitlines()[:-1]))
        result = subprocess.run(
            [sys.executable, "-IS", str(script)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Incomplete trial set", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_incomplete_rerun_cannot_reuse_a_previous_result(self):
        audit(self.dev, self.checks)
        for path in (self.dev, self.checks):
            text = path.read_text()
            for invalid in ("", text.split("\n", 1)[1], text.replace("-v2", "-v3")):
                path.write_text(invalid)
                with self.assertRaises(ValueError):
                    audit(self.dev, self.checks)
            path.write_text(text)

    def test_malformed_evidence_stops_the_audit(self):
        text = self.dev.read_text()
        for replacement in (
            '"payments":[8],"payments":[12]',
            '"payments":null',
            '"payments":[12],"confirmed":12',
            '"payments":[true]',
        ):
            self.dev.write_text(text.replace('"payments":[12]', replacement))
            with self.assertRaises(ValueError):
                audit(self.dev, self.checks)

    def test_reject_overlap_and_reused_versions_in_the_plan(self):
        first, second, *rest = EDITS
        for change in (
            replace(first, target=first.development),
            replace(first, regression=second.target),
            replace(first, candidate=second.candidate),
        ):
            with self.assertRaisesRegex(ValueError, "request ID|distinct name"):
                audit(self.dev, self.checks, (change, second, *rest))


if __name__ == "__main__":
    unittest.main()
