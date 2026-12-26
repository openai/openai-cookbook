import unittest
from contextlib import redirect_stdout
from datetime import date
from io import StringIO

from sample_report import (
    markdown,
    missing_triggers,
    report,
    unlisted_manifests,
    workflow_paths,
)


class EvidenceTests(unittest.TestCase):
    today = date(2026, 12, 18)
    sample = dict(
        entry="examples/demo.py",
        stage="candidate",
        owner=None,
        models=[],
        tests=None,
        guide=None,
        source="examples/demo.py",
        dependencies=[],
        review_by=None,
    )

    def test_no_blanket_passes(self):
        (row,) = report([self.sample], self.today)
        checks = row["evidence"]
        self.assertEqual(len(checks), 10)
        self.assertEqual(list(checks.values()).count("manual"), 4)
        self.assertEqual(checks["Models and tests"], "missing")
        self.assertEqual(checks["Reproducibility"], "recorded")
        self.assertEqual(checks["Lifecycle"], "missing")
        self.assertNotIn("pass", checks.values())

    def test_due_today_is_current_and_overdue_is_visible(self):
        entries = [
            dict(self.sample, review_by=day) for day in ("2026-12-17", "2026-12-18")
        ]
        rows = report(entries, self.today)
        output = StringIO()
        with redirect_stdout(output):
            markdown(rows, self.today)
        self.assertIn("| Lifecycle | 1 | 0 | 1 | 0 |", output.getvalue())
        self.assertIn("Lifecycle (overdue)", output.getvalue())
        self.assertIn("| Owner | 0 | 2 | 0 | 0 |", output.getvalue())

    def test_due_window_owner_and_known_shutdowns(self):
        entries = [
            dict(
                self.sample,
                owner="@org/team",
                review_by=day,
                models=["Old", "next", "other"],
            )
            for day in ("2026-12-17", "2026-12-18", "2027-01-17", "2027-01-18", None)
        ]
        days = {"old": "2026-12-18", "next": "2027-02-01"}
        rows = report(entries, self.today, paths=set(), shutdowns=days)
        self.assertEqual(
            [r["review_due_soon"] for r in rows], [False, True, True, False, False]
        )
        self.assertEqual(rows[0]["missing_fields"], ["guide", "tests"])
        self.assertIn("review_by", rows[-1]["missing_fields"])
        output = StringIO()
        with redirect_stdout(output):
            markdown(rows, self.today)
        self.assertIn("`@org/team`", output.getvalue())
        self.assertIn("`Old` retired 2026-12-18", output.getvalue())
        self.assertIn("`next` retires 2027-02-01", output.getvalue())
        self.assertIn("Check CI filters for `examples/demo.py`", output.getvalue())

    def test_path_filters_distinguish_neighbors_and_deduplicate(self):
        sample = dict(
            self.sample,
            tests=["examples/app/test.py", "examples/app2/test.py"],
            dependencies=["examples/app/nested/uv.lock"],
        )
        self.assertEqual(
            missing_triggers(sample, {"examples/app/**"}),
            [
                "examples/app2/test.py",
                "examples/demo.py",
            ],
        )
        paths = workflow_paths()
        self.assertIn("examples/chatgpt/sharepoint_site_access/**", paths)
        self.assertIn("examples/audio/duplex_voice_agent_evaluation/**", paths)
        self.assertIn(
            "examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/**", paths
        )

    def test_manifests_outside_catalog_are_data_only(self):
        known = "examples/demo/pyproject.toml"
        other = "examples/app/requirements-dev.txt"
        unusual = "examples/`\n# heading/package.json"
        files = [known, other, unusual, "examples/app/docs.md"]
        matches = unlisted_manifests([dict(self.sample, dependencies=[known])], files)
        self.assertEqual(matches, sorted([unusual, other]))
        output = StringIO()
        with redirect_stdout(output):
            markdown(report([self.sample], self.today), self.today, matches)
        self.assertNotIn("\n# heading", output.getvalue())
        self.assertIn(other, output.getvalue())
