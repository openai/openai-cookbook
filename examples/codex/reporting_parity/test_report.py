"""Verify the synthetic report and the command-line contract without Codex."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import report


class ParityTests(unittest.TestCase):
    def test_draft_exposes_two_ties_and_a_grouping_error(self):
        with patch("sys.argv", ["report.py"]), self.assertRaises(SystemExit) as error:
            report.main()
        self.assertEqual(
            str(error.exception).splitlines(),
            [
                "0001: expected 1.01, got 1.00",
                "0002: expected -1.01, got -1.00",
                "0003: expected 0.01, got 0.00",
            ],
        )

    def test_only_one_rule_matches_the_reference(self):
        matches = []
        for stage in ("row", "account"):
            for ties in ("even", "away"):
                actual = report.report(report.ROWS, stage=stage, ties=ties)
                if not report.differences(actual):
                    matches.append((stage, ties))
        self.assertEqual(matches, [("account", "away")])

    def test_missing_extra_and_reformatted_accounts_fail(self):
        actual = dict(report.REFERENCE)
        del actual["0001"]
        actual["0004"] = "2.540"
        actual["1"] = "1.01"
        issues = report.differences(actual)
        self.assertEqual([item.split(":")[0] for item in issues], ["0001", "0004", "1"])

    def test_signed_zero_preserves_the_legacy_format(self):
        rows = (("0001", "-0.004"),)
        with patch.object(report, "REFERENCE", {"0001": "0.00"}):
            for ties in ("even", "away"):
                with self.subTest(ties=ties):
                    by_row = report.report(rows, stage="row", ties=ties)
                    by_account = report.report(rows, stage="account", ties=ties)
                    self.assertEqual(by_row, {"0001": "0.00"})
                    self.assertEqual(by_account, {"0001": "-0.00"})
                    self.assertEqual(report.differences(by_row), [])
                    self.assertEqual(
                        report.differences(by_account),
                        ["0001: expected 0.00, got -0.00"],
                    )

    def test_input_order_preserves_totals(self):
        actual = report.report(reversed(report.ROWS), stage="account", ties="away")
        self.assertEqual(actual, report.REFERENCE)

    def test_prompt_contains_the_fixed_inputs_and_reference(self):
        with (
            patch("sys.argv", ["report.py", "--prompt"]),
            redirect_stdout(io.StringIO()) as output,
        ):
            report.main()
        self.assertIn(str(report.ROWS), output.getvalue())
        self.assertIn(str(report.REFERENCE), output.getvalue())

    def test_command_checks_the_rule_against_the_fixture(self):
        with (
            patch("sys.argv", ["report.py", "--check"]),
            patch("sys.stdin", io.StringIO("account away\n")),
            redirect_stdout(io.StringIO()) as output,
        ):
            report.main()
        self.assertIn("All 4 accounts match", output.getvalue())

    def test_reject_invalid_or_incorrect_suggestions(self):
        for answer in (
            "",
            "account",
            "account away extra",
            "row away",
            "eval code",
            "account even",
        ):
            with (
                self.subTest(answer=answer),
                patch("sys.argv", ["report.py", "--check"]),
                patch("sys.stdin", io.StringIO(answer)),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                report.main()
            self.assertNotEqual(error.exception.code, 0)
