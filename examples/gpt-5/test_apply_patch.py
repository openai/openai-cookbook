"""Run with uv run --with-requirements apply_patch.py python test_apply_patch.py."""

import unittest

from apply_patch import DiffError, process_patch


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


if __name__ == "__main__":
    unittest.main()
