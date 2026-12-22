# /// script
# requires-python = ">=3.11"
# dependencies = ["pandas>=3.1.2", "matplotlib>=3.11.2", "tabulate>=0.10.0"]
# ///

"""Exercise the bundled CSV script without uploading a skill."""

import json
import os
import runpy
import subprocess
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class CsvSkillTests(unittest.TestCase):
    folder = Path(__file__).resolve().with_name("csv_insights_skill")
    script = folder / "run.py"
    sample = (folder / "assets/example.csv").read_text(encoding="utf-8")

    def run_skill(self, data):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "input.csv").write_text(data, encoding="utf-8")
        subprocess.run(
            [sys.executable, str(self.script), "--input", "input.csv", "--outdir", "out"],
            cwd=root,
            env={**os.environ, "MPLBACKEND": "Agg"},
            check=True,
            timeout=60,
        )
        return root / "out"

    def test_disabled_notebook_runs_without_the_sdk(self):
        notebook = json.loads((self.folder.parent / "skills_in_api.ipynb").read_text())
        script = "\n".join("".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code")
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-c", script], cwd=self.folder.parent,
            env={"RUN_SKILLS_API": "0"}, capture_output=True, text=True, timeout=10, check=True,
        )
        self.assertEqual(result.stdout.count("Skipped live API request."), 2)

    def test_local_shell_does_not_reuse_the_offline_output_directory(self):
        notebook = json.loads((self.folder.parent / "skills_in_api.ipynb").read_text())
        cells = ["".join(cell["source"]) for cell in notebook["cells"]]
        offline, = (text for text in cells if "python csv_insights_skill/run.py" in text)
        local, = (text for text in cells if "skill_path = Path(" in text)
        folder = offline.split("--outdir ", 1)[1].split()[0]
        self.assertNotIn(folder, local)
        self.assertIn("local-shell-output", local)

    def test_refuses_stale_output(self):
        output = self.run_skill(self.sample)
        previous = (output / "plot.png").read_bytes()
        result = subprocess.run(
            [sys.executable, str(self.script), "--input", "input.csv", "--outdir", "out"],
            cwd=output.parent, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("new or empty", result.stderr)
        self.assertEqual((output / "plot.png").read_bytes(), previous)

    def test_bundled_input(self):
        output = self.run_skill(self.sample)
        report = (output / "report.md").read_text(encoding="utf-8")
        self.assertIn("**Rows:** 3", report)
        self.assertIn("**Columns:** 3", report)
        self.assertIn("`quantity`: 1", report)
        self.assertTrue((output / "plot.png").read_bytes().startswith(b"\x89PNG"))

    def test_empty_numeric_column_has_no_histogram(self):
        output = self.run_skill("quantity,category\n,books\n,games\n")
        self.assertTrue((output / "report.md").exists())
        self.assertFalse((output / "plot.png").exists())

    def test_uses_next_numeric_column_when_first_is_empty(self):
        output = self.run_skill("quantity,price\n,12\n,15\n")
        self.assertTrue((output / "plot.png").is_file())

    def test_histogram_skips_infinite_values_and_columns(self):
        output = self.run_skill("quantity,price\ninf,12\n-inf,inf\n,15\n")
        report = (output / "report.md").read_text(encoding="utf-8")
        self.assertIn("Infinite values are excluded", report)
        self.assertIn("`quantity`: 1", report)
        self.assertTrue((output / "plot.png").is_file())

    def test_histogram_receives_only_finite_values_from_the_first_usable_column(self):
        import pandas as pd

        make_plot = runpy.run_path(str(self.script))["make_plot"]
        cases = [
            ("inf,12\n-inf,inf\n,18\n", "price", [12.0, 18.0]),
            ("0,12\n-inf,inf\n4,18\n", "quantity", [0.0, 4.0]),
        ]
        for rows, column, values in cases:
            with self.subTest(column=column), TemporaryDirectory() as tmp:
                df = pd.read_csv(StringIO("quantity,price\n" + rows))
                with patch.object(pd.Series, "hist", autospec=True) as hist:
                    make_plot(df, Path(tmp) / "plot.png")
                hist.assert_called_once()
                series = hist.call_args.args[0]
                self.assertEqual(series.name, column)
                self.assertEqual(series.tolist(), values)

    def test_no_histogram_without_finite_values(self):
        output = self.run_skill("quantity,category\ninf,books\n-inf,games\n")
        self.assertTrue((output / "report.md").is_file())
        self.assertFalse((output / "plot.png").exists())


if __name__ == "__main__":
    unittest.main()
