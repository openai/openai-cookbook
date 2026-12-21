"""Check notebook setup and synthetic data without running a live agent."""

import json
import os
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

NOTEBOOK = Path(__file__).with_name("agent_improvement_loop.ipynb")


def run_setup():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    scope = {}
    with (
        patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
        patch("shutil.which", return_value="npx"),
        patch("openai.OpenAI"),
        redirect_stdout(StringIO()),
    ):
        for cell in cells:
            if cell["cell_type"] != "code":
                continue
            source = "".join(cell["source"])
            if source.startswith(("%%", "%pip")):
                continue
            # Execute only code from the checked-in notebook.
            exec(source, scope)  # noqa: S102
            if "dataset" in scope:
                break
    return scope


class WorkspaceTests(unittest.TestCase):
    def test_rerun_keeps_previous_handoff_and_traces(self):
        with TemporaryDirectory() as temp, chdir(temp):
            Path("registry.yaml").touch()
            first = run_setup()
            handoff = first["ARTIFACT_DIR"] / "codex_handoff.md"
            handoff.write_text("review notes", encoding="utf-8")
            first["HALO_TRACE_PATH"].write_text("old trace", encoding="utf-8")
            second = run_setup()
            self.assertNotEqual(first["ARTIFACT_DIR"], second["ARTIFACT_DIR"])
            self.assertEqual(handoff.read_text(encoding="utf-8"), "review notes")
            self.assertTrue(first["HALO_TRACE_PATH"].is_file())
            self.assertFalse(second["HALO_TRACE_PATH"].exists())
            self.assertTrue(second["TRACE_DIR"].is_dir())

    def test_rebuilding_the_dataset_keeps_local_edits(self):
        with TemporaryDirectory() as temp, chdir(temp):
            scope = run_setup()
            original = scope["dataset"] / "overview.md"
            original.write_text("my edits", encoding="utf-8")
            fresh = scope["generate_acquisition_diligence_workspace"]()
            manifest = json.loads((fresh / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(original.read_text(encoding="utf-8"), "my edits")
            self.assertEqual(manifest["files"], sorted(scope["WORKSPACE_FILES"]))
            for name in manifest["files"]:
                self.assertTrue((fresh / name).is_file())


if __name__ == "__main__":
    unittest.main()
