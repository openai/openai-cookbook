# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=3.72.0", "pillow>=13.0.0"]
# ///

"""Run the transparent image notebook offline with uv run test_transparent_image_assets.py."""

import json
import os
import shutil
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent
NOTEBOOK = ROOT / "transparent-image-assets-for-campaigns-and-presentations.ipynb"


def run_notebook():
    scope = {}
    notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            # Run only the code cells from this checked-in notebook.
            exec(compile("".join(cell["source"]), str(NOTEBOOK), "exec"), scope)  # noqa: S102
    return scope


class AssetTests(unittest.TestCase):
    def test_bundled_assets_need_no_api_calls(self):
        with TemporaryDirectory() as directory, chdir(directory):
            assets = Path("images/transparent-image-assets")
            shutil.copytree(ROOT / assets, assets)
            with (
                patch.dict(
                    os.environ, {"OPENAI_API_KEY": "", "RUN_IMAGE_GENERATION": ""}
                ),
                patch("openai.OpenAI") as client,
            ):
                scope = run_notebook()
                client.assert_not_called()
            with Image.open("merchandise-print-mockups.png") as preview:
                self.assertEqual(preview.size, (1600, 1020))
                preview.verify()
            check = scope["check_transparency"]
            for mode, color in [
                ("RGB", "white"),
                ("RGBA", "white"),
                ("RGBA", (0, 0, 0, 0)),
            ]:
                with (
                    self.subTest(mode=mode, color=color),
                    self.assertRaises(ValueError),
                ):
                    check(Image.new(mode, (2, 2), color), "invalid")

    def test_live_generation_requires_credentials(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "", "RUN_IMAGE_GENERATION": "1"}),
            patch("openai.OpenAI") as client,
        ):
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                run_notebook()
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
