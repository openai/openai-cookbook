"""Test the starter download with only the Python standard library."""

import hashlib
import json
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_starter as starter


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name) / "starter.zip"
        self.enterContext(patch.object(starter, "ARCHIVE", self.archive))

    def test_source_round_trip_and_read_only_check(self):
        with patch.object(sys, "argv", ["package_starter.py"]):
            starter.main()
        with zipfile.ZipFile(self.archive) as archive:
            manifest = json.loads(archive.read(starter.PREFIX + "source-manifest.json"))
            self.assertEqual(
                set(archive.namelist()),
                {starter.PREFIX + name for name in starter.source_files()}
                | {starter.PREFIX + "source-manifest.json"},
            )
            for item in manifest["files"]:
                data = archive.read(starter.PREFIX + item["path"])
                self.assertEqual(hashlib.sha256(data).hexdigest(), item["sha256"])
        with patch.object(sys, "argv", ["package_starter.py", "--check"]):
            starter.main()
            self.archive.write_bytes(b"outdated")
            with self.assertRaisesRegex(SystemExit, "stale"):
                starter.main()
            self.assertEqual(self.archive.read_bytes(), b"outdated")

    def test_invalid_replacement_keeps_previous_download(self):
        original = starter.build_archive({"README.md": b"last known good"})
        self.archive.write_bytes(original)
        with self.assertRaises(zipfile.BadZipFile):
            starter.publish_archive(b"truncated")
        self.assertEqual(self.archive.read_bytes(), original)
        self.assertEqual(list(self.archive.parent.iterdir()), [self.archive])

    def test_repeated_builds_have_identical_bytes(self):
        files = {"src/demo.mjs": b"// demo", "README.md": b"guide"}
        self.assertEqual(
            starter.build_archive(files),
            starter.build_archive(dict(reversed(files.items()))),
        )


if __name__ == "__main__":
    unittest.main()
