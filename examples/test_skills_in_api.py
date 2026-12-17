# /// script
# requires-python = ">=3.11"
# dependencies = ["pandas>=3.1.2", "matplotlib>=3.11.2", "tabulate>=0.10.0"]
# ///

"""Exercise the CSV script in skills_in_api.ipynb without uploading a skill."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class CsvSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        notebook = json.loads(
            Path(__file__).with_name("skills_in_api.ipynb").read_text(encoding="utf-8")
        )
        cells = ["".join(cell["source"]) for cell in notebook["cells"]]
        (cls.script,) = (cell for cell in cells if "def write_report(" in cell)
        (sample,) = (cell for cell in cells if "```csv" in cell)
        cls.sample = sample.split("```csv\n", 1)[1].split("```", 1)[0]

    def run_skill(self, data):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "run.py").write_text(self.script, encoding="utf-8")
        (root / "input.csv").write_text(data, encoding="utf-8")
        subprocess.run(
            [sys.executable, "run.py", "--input", "input.csv", "--outdir", "out"],
            cwd=root,
            env={**os.environ, "MPLBACKEND": "Agg"},
            check=True,
            timeout=60,
        )
        return root / "out"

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


if __name__ == "__main__":
    unittest.main()
