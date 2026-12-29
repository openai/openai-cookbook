import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jsonschema.exceptions import ValidationError

from sample_catalog import validate


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root / "examples").mkdir()
        for filename in ("run.py", "test.py"):
            (self.root / "examples" / filename).touch()
        self.entry = dict(
            entry="examples/run.py",
            source="examples/run.py",
            owner="@example",
            stage="maintained",
            guide="https://developers.openai.com/api/docs/guides/example",
            models=[],
            dependencies=[],
            tests=["examples/test.py"],
            review_by="2027-01-01",
        )

    def test_candidate_can_lack_evidence(self):
        validate([self.entry], self.root)
        validate([dict(self.entry, owner=None, stage="candidate")], self.root)
        for key in (
            "owner",
            "tests",
            "models",
            "dependencies",
            "guide",
            "review_by",
            "source",
        ):
            with self.subTest(key=key), self.assertRaises(ValidationError):
                validate([{**self.entry, key: None}], self.root)

    def test_article_can_be_the_guide_only(self):
        (self.root / "articles").mkdir()
        for name in ("articles/guide.md", "articles/guide.mdx"):
            (self.root / name).touch()
            validate([dict(self.entry, entry=name)], self.root)
            for field in ("source", "dependencies", "tests"):
                value = name if field == "source" else [name]
                with (
                    self.subTest(field=field, name=name),
                    self.assertRaises(ValidationError),
                ):
                    validate([{**self.entry, field: value}], self.root)

        (self.root / "articles/run.py").touch()
        with self.assertRaises(ValidationError):
            validate([dict(self.entry, entry="articles/run.py")], self.root)
        with self.assertRaises(ValueError):
            validate([dict(self.entry, entry="articles/missing.md")], self.root)
        with self.assertRaises(ValueError):
            validate(
                [dict(self.entry, entry="articles/../articles/guide.md")], self.root
            )

    def test_rejects_duplicates_and_bad_references(self):
        with self.assertRaises(ValueError):
            validate([self.entry, self.entry], self.root)
        (self.root / "examples/link.py").symlink_to(self.root / "examples/run.py")
        for source in (
            "examples/link.py",
            "examples/absent",
            "examples/../examples/run.py",
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                validate([dict(self.entry, source=source)], self.root)

    def test_single_line_fields_reject_trailing_newlines(self):
        for change in (
            {"owner": "@org/team\n"},
            {"models": ["gpt-4\n"]},
            {"guide": f"{self.entry['guide']}\n"},
            {"tests": ["examples/test.py\n"]},
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                validate([{**self.entry, **change}], self.root)

    def test_rejects_invalid_metadata(self):
        for change in (
            {"review_by": "2026-02-30"},
            {"guide": "https://developers.openai.com.evil/"},
            {"tests": []},
            {"owner": "unassigned"},
            {"extra": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                validate([{**self.entry, **change}], self.root)


if __name__ == "__main__":
    unittest.main()
