"""Exercise the checker with the repository schemas and isolated content files."""

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

import check_registry

ARTICLE = {
    "title": "Guide",
    "path": "guide.md",
    "slug": "guide",
    "tags": [],
    "authors": ["writer"],
}
PROFILE = {
    "name": "Writer",
    "website": "https://example.org",
    "avatar": "https://example.org/photo.png",
}


class RegistryTests(unittest.TestCase):
    def setUp(self):
        sandbox = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = sandbox / "repo"
        self.root.mkdir()
        (sandbox / "outside.md").touch()
        for name in ("guide.md", "other.md"):
            (self.root / name).touch()
        self.registry = self.root / "registry.yaml"
        self.authors = self.root / "authors.yaml"
        self.write_entries(ARTICLE)
        self.authors.write_text(yaml.safe_dump({"writer": PROFILE}), encoding="utf-8")

    def write_entries(self, *entries):
        self.registry.write_text(yaml.safe_dump(list(entries)), encoding="utf-8")

    def check(self, expected_status=1, *, previous=()):
        output = io.StringIO()
        with redirect_stdout(output):
            status = check_registry.main(self.root, previous=previous)
        self.assertEqual(status, expected_status, output.getvalue())
        return output.getvalue()

    def test_valid_dates_and_optional_author_profiles(self):
        self.authors.write_text("{}\n", encoding="utf-8")
        for date in ("2024-02-29", "'2024-02-29'"):
            with self.subTest(date=date):
                self.registry.write_text(
                    yaml.safe_dump([ARTICLE]) + f"  date: {date}\n", encoding="utf-8"
                )
                self.check(0)

    def test_invalid_dates(self):
        for date in ("2025-02-29", "'2025-02-29'", "2024-02-29T00:00:00Z"):
            with self.subTest(date=date):
                self.registry.write_text(
                    yaml.safe_dump([ARTICLE]) + f"  date: {date}\n", encoding="utf-8"
                )
                self.assertIn("registry.yaml[0].date", self.check())

    def test_schema_errors_in_both_files(self):
        self.write_entries({"title": "Missing fields"}, dict(ARTICLE, redirects=[42]))
        self.authors.write_text("writer: {name: Writer, extra: 1}\n", encoding="utf-8")
        errors = self.check()
        for field in (
            "'path'",
            "redirects[0]",
            "authors.yaml.writer",
            "'avatar'",
            "'extra'",
        ):
            self.assertIn(field, errors)

    def test_invalid_uris_do_not_hide_entry_errors(self):
        profile = dict(
            PROFILE, website="not a uri", avatar="https://example.org/image\n"
        )
        self.authors.write_text(yaml.safe_dump({"writer": profile}), encoding="utf-8")
        self.write_entries(dict(ARTICLE, path="missing.md", redirects=["guide"]))
        errors = self.check()
        for field in ("writer.website", "writer.avatar", "missing.md", "redirects[0]"):
            self.assertIn(field, errors)

    def test_duplicate_keys_before_schema_validation(self):
        for file, text, key in (
            (self.registry, "- path: missing.md\n  'path': guide.md\n", "path"),
            (self.authors, "writer: {}\nwriter: {}\n", "writer"),
            (self.authors, "writer:\n  name: First\n  name: Last\n", "name"),
        ):
            with self.subTest(key=key):
                file.write_text(text, encoding="utf-8")
                self.assertIn(f"duplicate key '{key}'", self.check())

    def test_malformed_metadata(self):
        for text in (
            "",
            "[]",
            "42: {}",
            "writer: [",
            "writer: &cycle [*cycle]",
            "writer: !!bool invalid",
            "writer: !!int ''",
            r'writer: "\UFFFFFFFF"',
            "{}\n---\n{}",
        ):
            with self.subTest(text=text):
                self.authors.write_text(text, encoding="utf-8")
                self.assertIn("authors.yaml", self.check())

    def test_missing_or_symlinked_metadata(self):
        self.authors.unlink()
        self.assertIn("authors.yaml", self.check())
        outside = self.root.parent / "profiles.yaml"
        outside.write_text("{}\n", encoding="utf-8")
        self.authors.symlink_to(outside)
        self.assertIn("authors.yaml", self.check())

    def test_simple_aliases_work_but_nested_expansion_is_rejected(self):
        self.registry.write_text(
            "- title: Guide\n  path: guide.md\n  slug: guide\n"
            "  authors: &names [writer]\n  tags: *names\n",
            encoding="utf-8",
        )
        self.check(0)
        self.authors.write_text("a: &a [x]\nb: &b [*a, *a]\n", encoding="utf-8")
        self.assertIn("aliases inside anchors", self.check())

    def test_diagnostics_cannot_inject_workflow_commands(self):
        self.authors.write_text(
            '"name\\n::warning::message##[error]": null\n', encoding="utf-8"
        )
        output = self.check()
        self.assertNotIn("##[", output)
        self.assertEqual(len(output.splitlines()), 1)

    def test_missing_or_escaped_files_and_invalid_components(self):
        (self.root / ".git").touch()
        for path in (
            "missing.md",
            ".git",
            "",
            ".",
            "../outside.md",
            str(self.root / "guide.md"),
            "missing/../guide.md",
            "other.md/../guide.md",
            "guide.md/",
            "guide.md/.",
            "bad\0path",
        ):
            with self.subTest(path=path):
                self.write_entries(dict(ARTICLE, path=path))
                self.assertIn("registry.yaml[0].path", self.check())

    def test_symlinks(self):
        link = self.root / "link.md"
        self.write_entries(dict(ARTICLE, path="link.md"))
        for target in ("../outside.md", "missing.md", "link.md"):
            with self.subTest(target=target):
                link.symlink_to(target)
                self.assertIn("registry.yaml[0].path", self.check())
                link.unlink()
        link.symlink_to("guide.md")
        self.check(0)
        self.write_entries(ARTICLE, dict(ARTICLE, path="link.md", slug="other"))
        self.assertIn("already used at [0].path", self.check())

    def test_duplicate_paths_and_slugs(self):
        self.write_entries(ARTICLE, dict(ARTICLE, path="./guide.md"))
        errors = self.check()
        self.assertIn("already used at [0].path", errors)
        self.assertIn("already used at [0].slug", errors)

    def test_redirects_share_the_slug_namespace_in_either_order(self):
        other = dict(ARTICLE, slug="other", path="other.md")
        self.write_entries(dict(ARTICLE, redirects=["old-guide"]), other)
        self.check(0)
        for first, second in (
            (["other"], []),
            ([], ["guide"]),
            (["guide"], []),
            (["old"], ["old"]),
            ([], ["old", "old"]),
        ):
            with self.subTest(first=first, second=second):
                self.write_entries(
                    dict(ARTICLE, redirects=first), dict(other, redirects=second)
                )
                errors = self.check()
                self.assertIn("redirects", errors)
                self.assertIn("already used", errors)

    def test_notebook_conversion_preserves_the_file_url(self):
        previous = [dict(ARTICLE, path="Guide.ipynb")]
        self.assertIn("/cookbook/guide.ipynb", self.check(previous=previous))
        self.write_entries(dict(ARTICLE, redirects=["guide.ipynb"]))
        self.check(0, previous=previous)

    def test_move_requires_html_markdown_and_existing_aliases(self):
        previous = [dict(ARTICLE, path="AWS/Guide.mdx", redirects=["legacy.ipynb"])]
        paths = ["aws/guide", "aws/guide.md", "aws/guide.mdx", "legacy.ipynb"]
        self.write_entries(dict(ARTICLE, redirects=paths))
        self.check(0, previous=previous)
        for missing in paths:
            with self.subTest(missing=missing):
                self.write_entries(
                    dict(ARTICLE, redirects=[p for p in paths if p != missing])
                )
                self.assertIn(f"/cookbook/{missing}", self.check(previous=previous))

    def test_alias_cannot_switch_guides_or_be_shadowed(self):
        first = dict(ARTICLE, redirects=["old.ipynb"])
        other = dict(ARTICLE, slug="other", path="other.md")
        self.write_entries(ARTICLE, dict(other, redirects=["/OLD.ipynb/"]))
        self.assertIn("old.ipynb", self.check(previous=[first, other]))
        for alias in ("/OLD.ipynb/", "GUIDE", "Guide.md"):
            with self.subTest(alias=alias):
                self.write_entries(first, dict(other, redirects=[alias]))
                self.assertIn("already used", self.check())

    def test_slug_rename_keeps_the_public_paths_together(self):
        previous = [dict(ARTICLE, redirects=["old.ipynb"])]
        self.write_entries(dict(ARTICLE, slug="renamed", redirects=["/Old.ipynb/"]))
        self.check(0, previous=previous)
        self.write_entries(dict(ARTICLE, slug="renamed"))
        self.assertIn("old.ipynb", self.check(previous=previous))

    def test_removed_entry_cannot_drop_its_public_urls(self):
        self.write_entries()
        self.assertIn("/cookbook/guide.md", self.check(previous=[ARTICLE]))


if __name__ == "__main__":
    unittest.main()
