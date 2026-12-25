"""Check the Python launchers without installing frontend dependencies."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples._frontend import ensure_frontend


class FrontendTest(unittest.TestCase):
    def test_requires_npm_for_web_mode(self):
        with (
            patch("shutil.which", return_value=None),
            self.assertRaisesRegex(SystemExit, "Node.js"),
        ):
            ensure_frontend(Path(), Path())

    @patch("shutil.which", return_value="npm")
    @patch.dict(os.environ, OPENAI_API_KEY="test", WAREHOUSE_URL="test")
    def test_install_and_rebuild(self, _which):
        with TemporaryDirectory() as tmp, patch("subprocess.run") as run:
            root = Path(tmp)
            source = root / "frontend"
            source.mkdir()
            for name in (
                "package.json",
                "package-lock.json",
                "tsconfig.json",
                "vite.config.ts",
            ):
                (root / name).touch()
            (source / "main.ts").touch()
            (root / "node_modules").mkdir()

            def commands():
                run.reset_mock()
                ensure_frontend(root, source)
                for call in run.call_args_list:
                    self.assertNotIn("OPENAI_API_KEY", call.kwargs["env"])
                    self.assertNotIn("WAREHOUSE_URL", call.kwargs["env"])
                    self.assertEqual(call.kwargs["cwd"], root)
                    self.assertTrue(call.kwargs["check"])
                return [call.args[0][1] for call in run.call_args_list]

            self.assertEqual(commands(), ["ci", "run"])
            (root / "node_modules/vite").mkdir()
            (root / "node_modules/vite/package.json").touch()
            (root / "dist/assets").mkdir(parents=True)
            (root / "dist/index.html").touch()
            self.assertEqual(commands(), [])
            (source / "main.ts").write_text("export {}")
            self.assertEqual(commands(), ["run"])
            (root / "package-lock.json").write_text("{}")
            self.assertEqual(commands(), ["ci", "run"])
            (root / "dist/index.html").unlink()
            self.assertEqual(commands(), ["run"])
