"""Run with python -m unittest discover from this directory."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import fact_check
import finetune


class EvidenceTests(unittest.TestCase):
    def test_excerpts_are_the_source_of_truth_for_urls(self):
        web = Mock()
        web.search.return_value.results = [
            SimpleNamespace(url="https://example.org", excerpts=["An excerpt."])
        ]
        with patch.object(
            fact_check,
            "complete",
            side_effect=[
                ["one", "one", "two"],
                {"label": "true", "reason": "Supported", "sources": [1, 1]},
            ],
        ):
            reports = fact_check.check_text("article", None, web, 1)
        self.assertEqual(
            reports[0]["evidence"],
            [{"url": "https://example.org", "excerpt": "An excerpt."}],
        )
        web.search.assert_called_once()

    def test_unknown_or_noninteger_citation(self):
        for ids in ([], [0], [2], [-1], [True], ["1"]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                fact_check.validate_verdict(
                    "claim",
                    {"label": "true", "reason": "guess", "sources": ids},
                    [fact_check.EXAMPLE],
                )

    def test_no_evidence_falls_back_to_uncertain(self):
        web = Mock()
        web.search.return_value.results = []
        with patch.object(fact_check, "complete", return_value=["claim"]) as ask:
            report = fact_check.check_text("text", None, web, 3)
        self.assertEqual(report[0]["label"], "uncertain")
        ask.assert_called_once()

    def test_reject_unexpected_model_output(self):
        with (
            patch.object(fact_check, "complete", return_value={"claim": 1}),
            self.assertRaises(ValueError),
        ):
            fact_check.check_text("article", None, None, 3)


class TrainingTests(unittest.TestCase):
    def test_layers(self):
        self.assertEqual(len(set(finetune.TARGETS)), 6)
        self.assertEqual({t.split(".")[0] for t in finetune.TARGETS}, {"7", "15", "23"})

    def test_existing_directory_is_protected(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(FileExistsError):
            finetune.train(Path(d), 1)

    def test_invalid_arguments_before_gpu_setup(self):
        for args in (
            ["train", "--max-steps", "0"],
            ["evaluate", "--output", "missing"],
        ):
            with (
                patch.object(sys, "argv", ["train.py", *args]),
                patch("sys.stderr"),
                self.assertRaises(SystemExit) as error,
            ):
                finetune.main()
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
