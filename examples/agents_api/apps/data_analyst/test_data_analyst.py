# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///

"""Run offline with uv run test_data_analyst.py from this directory."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.data_analyst.memory import MemoryStore

NOTE = "Monthly active user counts exclude internal accounts."


class MemorySearchTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = MemoryStore(Path(directory) / "memories.json")
        for region in range(10):
            self.store.save(
                {"note": f"Region {region} reports local currency.", "scope": "team"}
            )
        self.store.save({"note": NOTE, "scope": "team"})

    def search(self, query):
        return [
            memory["note"] for memory in self.store.search({"query": query})["memories"]
        ]

    def test_field_names_do_not_crowd_out_the_matching_note(self):
        self.assertEqual(self.search("monthly active user"), [NOTE])

    def test_stored_metadata_does_not_match_unrelated_notes(self):
        for query in ("team churn", "not churn"):
            with self.subTest(query=query):
                self.assertEqual(self.search(query), [])

    def test_query_without_search_terms_still_lists_memories(self):
        self.assertEqual(len(self.search("")), 10)


if __name__ == "__main__":
    unittest.main()
