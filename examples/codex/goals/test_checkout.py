"""Exercise the goal generator and the independent verifier without Codex."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import checkout


class CheckoutTests(unittest.TestCase):
    def test_goal_includes_every_measurement(self):
        output = io.StringIO()
        with patch("sys.argv", ["checkout.py"]), redirect_stdout(output):
            checkout.main()
        (line,) = output.getvalue().splitlines()
        self.assertTrue(line.startswith("/goal "))
        self.assertLessEqual(len(line), 4000)
        self.assertIn("strictly below 120 ms", line)
        self.assertIn("zero failed correctness tests", line)
        for workers, (failures, times) in checkout.RUNS.items():
            self.assertEqual(len(times), 20)
            self.assertIn(f"workers={workers} failures={failures} ms={times}", line)

    def test_nearest_rank_uses_the_correct_order_statistic(self):
        self.assertEqual(checkout.p95([9]), 9)
        self.assertEqual(checkout.p95(list(range(20, 0, -1))), 19)
        self.assertEqual(checkout.p95(list(range(1, 22))), 20)

    def test_verified_result(self):
        output = io.StringIO()
        with (
            patch("sys.argv", ["checkout.py", "--check"]),
            patch("sys.stdin", io.StringIO("4 120 117 112 101\n")),
            redirect_stdout(output),
        ):
            checkout.main()
        self.assertIn("8 workers: p95 101 ms, failed tests 1", output.getvalue())
        self.assertIn("Verified", output.getvalue())

    def test_rejects_bad_choices_and_incorrect_evidence(self):
        for proposal in (
            "2 120 117 112 101",  # Meets the boundary but must be strictly below it.
            "6 120 117 112 101",  # Passes but uses more workers.
            "8 120 117 112 101",  # Fastest, but fails a correctness test.
            "4 119 117 112 101",
            "4 120 117 101 112",
            "4 120 117 112",
            "4 120 117 112 101 extra",
            "",
        ):
            with self.subTest(proposal=proposal), redirect_stdout(io.StringIO()):
                self.assertFalse(checkout.check(proposal))

    def test_bad_input_exits_unsuccessfully(self):
        for value in ("", "bad\n"):
            with (
                self.subTest(value=value),
                patch("sys.argv", ["checkout.py", "--check"]),
                patch("sys.stdin", io.StringIO(value)),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as failure,
            ):
                checkout.main()
            self.assertNotEqual(failure.exception.code, 0)
