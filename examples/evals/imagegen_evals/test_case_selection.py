"""Offline CLI checks: python -m unittest discover -s examples/evals/imagegen_evals."""

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from editing_harness import run_imagegen_evals as editing
from generation_harness import run_imagegen_evals as generation


class CaseSelectionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.images = self.root / "images"
        self.images.mkdir()

    def run_cases(self, harness, *args):
        self.evaluate = Mock(return_value=[])
        argv = ["run_imagegen_evals.py", "--results-dir", str(self.root / "results"), *args]
        with (
            patch.object(sys, "argv", argv),
            patch.object(harness, "ROOT_DIR", self.root / "examples/evals/imagegen_evals"),
            patch.object(harness, "evaluate", self.evaluate),
            redirect_stdout(io.StringIO()),
        ):
            harness.main()
        return [call.kwargs["cases"][0].id for call in self.evaluate.call_args_list]

    def test_invalid_selection_stops_before_evaluation_or_output(self):
        for harness, valid in [(editing, "logo_year_edit"), (generation, "ui_checkout_mockup")]:
            for value in ["typo", f"{valid},typo", "", " , "]:
                with self.subTest(harness=harness.__name__, value=value):
                    with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit) as stopped:
                        self.run_cases(harness, "--cases", value)
                    self.assertEqual(stopped.exception.code, 2)
                    self.evaluate.assert_not_called()
                    self.assertIn("--cases", error.getvalue())
                    self.assertIn(valid, error.getvalue())
                    self.assertFalse((self.root / "results").exists())

    def test_logo_only_does_not_require_try_on_inputs(self):
        (self.images / "logo_generation_1.png").touch()
        self.assertEqual(self.run_cases(editing, "--cases", "logo_year_edit"), ["logo_year_edit"])

    def test_all_selected_inputs_are_checked_before_the_first_call(self):
        for filename in ["base_woman.png", "jacket.png"]:
            (self.images / filename).touch()
        with self.assertRaisesRegex(FileNotFoundError, "logo_generation_1.png"):
            self.run_cases(editing, "--cases", "vto_jacket_tryon,logo_year_edit")
        self.evaluate.assert_not_called()

    def test_omitting_cases_runs_both_and_duplicates_run_once(self):
        for filename in ["base_woman.png", "jacket.png", "logo_generation_1.png"]:
            (self.images / filename).touch()
        self.assertEqual(self.run_cases(editing), ["vto_jacket_tryon", "logo_year_edit"])
        self.assertEqual(self.run_cases(generation), ["ui_checkout_mockup", "coffee_flyer_generation"])
        self.assertEqual(
            self.run_cases(generation, "--cases", "ui_checkout_mockup, ui_checkout_mockup"),
            ["ui_checkout_mockup"],
        )
