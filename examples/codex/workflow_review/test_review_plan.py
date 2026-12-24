"""Check the planning example with synthetic input and no Codex credentials."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import review_plan

VALID = """PLANS.md
harness/build-log.md
harness/build/phase-00-repository-foundation.md
harness/build/phase-01-create-list.md
harness/build/phase-02-update-complete-delete.md
harness/build/phase-03-demo-verification.md
"""
PROPOSAL = Path(__file__).with_name("proposal.txt").read_text(encoding="utf-8")


class PlanReviewTests(unittest.TestCase):
    def test_prompt_includes_the_proposal_and_planning_boundary(self):
        with (
            patch("sys.argv", ["review_plan.py"]),
            redirect_stdout(io.StringIO()) as output,
        ):
            review_plan.main()
        self.assertIn(PROPOSAL, output.getvalue())
        self.assertIn("No phase has started", output.getvalue())
        self.assertIn("PLANS.md", output.getvalue())
        self.assertIn("harness/build-log.md", output.getvalue())

    def test_incomplete_proposal_reports_both_kinds_of_error(self):
        with (
            patch("sys.argv", ["review_plan.py", "--check"]),
            patch("sys.stdin", io.StringIO(PROPOSAL)),
            redirect_stderr(io.StringIO()) as error,
            self.assertRaises(SystemExit) as result,
        ):
            review_plan.main()
        self.assertEqual(result.exception.code, 1)
        self.assertIn("Missing: PLANS.md, harness/build-log.md", error.getvalue())
        self.assertIn("Unexpected path", error.getvalue())

    def test_corrected_paths_in_any_order(self):
        paths = "\n".join(reversed(VALID.splitlines()))
        with (
            patch("sys.argv", ["review_plan.py", "--check"]),
            patch("sys.stdin", io.StringIO(paths)),
            redirect_stdout(io.StringIO()) as output,
        ):
            review_plan.main()
        self.assertIn(paths, output.getvalue())

    def test_every_path_is_required(self):
        paths = VALID.splitlines()
        for path in paths:
            with self.subTest(path=path), redirect_stderr(io.StringIO()):
                self.assertFalse(review_plan.check([p for p in paths if p != path]))

    def test_reject_unexpected_or_duplicate_lines_without_echoing_them(self):
        for extra in ("PLANS.md", "../file", "app.py", "```", "", "\x1b[2J"):
            with self.subTest(extra=extra), redirect_stderr(io.StringIO()) as error:
                self.assertFalse(review_plan.check([*VALID.splitlines(), extra]))
                if extra:
                    self.assertNotIn(extra, error.getvalue())
