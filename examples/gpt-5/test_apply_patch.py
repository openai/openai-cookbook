"""Run with uv run --with-requirements apply_patch.py python test_apply_patch.py."""

import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

from apply_patch import DiffError, open_file, process_patch, remove_file, write_file


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.files = {"example.txt": "before\n"}

    def apply(self, body):
        return process_patch(
            f"*** Begin Patch\n{body}\n*** End Patch",
            self.files.__getitem__,
            self.files.__setitem__,
            self.files.__delitem__,
        )

    def test_update_in_memory(self):
        result = self.apply("*** Update File: example.txt\n@@\n-before\n+after")
        self.assertEqual(result, "Done!")
        self.assertEqual(self.files, {"example.txt": "after\n"})

    def test_missing_context_leaves_files_unchanged(self):
        with self.assertRaises(DiffError):
            self.apply("*** Update File: example.txt\n@@\n-absent\n+after")
        self.assertEqual(self.files, {"example.txt": "before\n"})


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        workspace = root / "workspace"
        workspace.mkdir()
        self.enterContext(chdir(workspace))
        self.outside = root / "outside.txt"
        self.outside.write_text("outside")
        self.source = Path("source.txt")
        self.source.write_text("before\n")

    def apply(self, body):
        return process_patch(
            f"*** Begin Patch\n{body}\n*** End Patch",
            open_file,
            write_file,
            remove_file,
        )

    def test_nested_add_update_move_and_delete(self):
        self.apply("*** Add File: sub/file.txt\n+one")
        self.apply("*** Update File: sub/file.txt\n@@\n-one\n+two")
        self.assertEqual(open_file("sub/file.txt"), "two")
        self.apply("*** Update File: sub/file.txt\n*** Move to: new/target.txt")
        self.assertFalse(Path("sub/file.txt").exists())
        self.assertEqual(open_file("new/target.txt"), "two")
        self.apply("*** Delete File: new/target.txt")
        self.assertFalse(Path("new/target.txt").exists())

    def test_reject_paths_outside_workspace(self):
        for path in (
            "../outside.txt",
            "sub/../../outside.txt",
            str(self.outside),
            r"..\outside.txt",
            r"C:\outside.txt",
            "C:outside.txt",
            r"\\host\share\file",
        ):
            with self.subTest(path=path):
                with self.assertRaises(DiffError):
                    open_file(path)
                with self.assertRaises(DiffError):
                    write_file(path, "changed")
                with self.assertRaises(DiffError):
                    remove_file(path)
                self.assertEqual(self.outside.read_text(), "outside")
        self.assertFalse(Path("sub").exists())

    def test_invalid_move_leaves_entire_patch_unapplied(self):
        for target in ("../outside.txt", str(self.outside), "./source.txt", ""):
            with self.subTest(target=target):
                with self.assertRaises(DiffError):
                    self.apply(
                        "*** Add File: earlier.txt\n+one\n"
                        f"*** Update File: source.txt\n*** Move to: {target}"
                    )
                self.assertFalse(Path("earlier.txt").exists())
                self.assertEqual(self.source.read_text(), "before\n")
                self.assertEqual(self.outside.read_text(), "outside")

    def test_move_cannot_overwrite_a_later_source(self):
        Path("next.txt").write_text("second")
        first = "*** Update File: source.txt\n*** Move to: next.txt"
        second = "*** Update File: next.txt\n*** Move to: last.txt"
        with self.assertRaises(DiffError):
            self.apply(f"{first}\n{second}")
        self.assertEqual(self.source.read_text(), "before\n")
        self.assertEqual(Path("next.txt").read_text(), "second")
        self.apply(f"{second}\n{first}")
        self.assertEqual(Path("next.txt").read_text(), "before\n")
        self.assertEqual(Path("last.txt").read_text(), "second")

    def test_move_requires_a_free_destination(self):
        target = Path("target.txt")
        target.write_text("keep")
        move = "*** Update File: source.txt\n*** Move to: target.txt"
        with self.assertRaises(DiffError):
            self.apply(move)
        self.assertEqual(target.read_text(), "keep")
        self.assertTrue(self.source.exists())
        self.apply(f"*** Delete File: target.txt\n{move}")
        self.assertEqual(target.read_text(), "before\n")
        self.assertFalse(self.source.exists())

    def test_reuse_deleted_file_as_directory(self):
        self.apply("*** Delete File: source.txt\n*** Add File: source.txt/item\n+new")
        self.assertEqual(open_file("source.txt/item"), "new")

    def test_reject_linked_files_and_directories(self):
        try:
            Path("link").symlink_to(self.outside)
            Path("parent").symlink_to(self.outside.parent, target_is_directory=True)
            Path("dangling").symlink_to(self.outside.parent / "missing")
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Windows requires permission to create symlinks")
            raise
        for path in ("link", "parent/outside.txt", "dangling"):
            with self.subTest(path=path):
                with self.assertRaises(DiffError):
                    self.apply(f"*** Delete File: {path}")
                with self.assertRaises(DiffError):
                    self.apply(f"*** Add File: {path}\n+changed")
                with self.assertRaises(DiffError):
                    self.apply(f"*** Update File: source.txt\n*** Move to: {path}")
                self.assertEqual(self.outside.read_text(), "outside")
                self.assertTrue(self.source.exists())
        self.assertFalse((self.outside.parent / "missing").exists())

    def test_reject_shared_file(self):
        os.link(self.outside, "shared")
        with self.assertRaises(DiffError):
            self.apply("*** Add File: shared\n+changed")
        self.assertEqual(self.outside.read_text(), "outside")


if __name__ == "__main__":
    unittest.main()
