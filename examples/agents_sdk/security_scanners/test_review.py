"""Regression tests use two real scanners and no network."""

import contextlib
import io
import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError

import evidence
import review


class SourceTests(unittest.TestCase):
    def test_repository_labels(self):
        self.assertEqual(evidence.repository_label(evidence.REPOSITORY), "crAPI")
        self.assertEqual(evidence.repository_label(evidence.REPOSITORY + "/"), "crAPI")
        self.assertEqual(evidence.repository_label(None), "fixture")

    def test_only_pinned_paths_and_no_redirects(self):
        with self.assertRaises(KeyError):
            evidence.download("../other.py")
        with self.assertRaises(ValueError):
            evidence.NoRedirect().redirect_request()

    def test_changed_file_never_reaches_a_scanner(self):
        with (
            patch("urllib.request.build_opener") as build,
            patch("evidence.scanner") as scan,
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            response = build.return_value.open.return_value.__enter__.return_value
            path = next(iter(evidence.TARGETS))
            response.geturl.return_value = f"https://raw.githubusercontent.com/OWASP/crAPI/{evidence.REVISION}/{path}"
            response.read.return_value = b"unverified source"
            evidence.collect(True)
        scan.assert_not_called()

    def test_cli_runs_both_scanners_on_a_single_call_offline(self):
        out = io.StringIO()
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}),
            patch("sys.argv", ["review.py"]),
            patch("evidence.download") as fetch,
            patch("review.live") as paid,
            contextlib.redirect_stdout(out),
        ):
            review.main()
        fetch.assert_not_called()
        paid.assert_not_called()
        report = json.loads(out.getvalue())
        self.assertEqual((report["alerts"], report["calls"]), (4, 1))
        self.assertEqual(
            [r["rules"] for r in report["observations"]],
            [["B113", "S113"], ["B501", "S501"]],
        )
        self.assertIsNone(report["suggested_goal"])

    def test_scanner_process_restricts_environment(self):
        with (
            patch.dict(
                os.environ, {"OPENAI_API_KEY": "unused", "PYTHONPATH": "unused"}
            ),
            patch("subprocess.run", return_value=SimpleNamespace(returncode=2)) as run,
            self.assertRaises(ValueError),
        ):
            evidence.scanner("bandit", evidence.DEMO)
        args = run.call_args
        self.assertEqual(args.args[0][1:4], ["-I", "-m", "bandit"])
        self.assertIs(args.kwargs["input"], evidence.DEMO)
        self.assertNotIn("OPENAI_API_KEY", args.kwargs["env"])
        self.assertNotIn("PYTHONPATH", args.kwargs["env"])
        self.assertFalse(args.kwargs.get("shell", False))
        self.assertEqual(args.kwargs["timeout"], 30)

    def test_incomplete_tool_output(self):
        for tool, result in [
            (
                "bandit",
                {"errors": ["scan failed"], "metrics": {"<stdin>": {}}, "results": []},
            ),
            ("bandit", {"errors": [], "metrics": {}, "results": []}),
            (
                "ruff",
                [{"code": "S113", "filename": "other.py", "location": {"row": 4}}],
            ),
            ("ruff", [{"code": "S000", "filename": "-", "location": {"row": 4}}]),
            ("ruff", [{"code": "S113", "filename": "-", "location": {"row": True}}]),
        ]:
            data = SimpleNamespace(returncode=1, stdout=json.dumps(result).encode())
            with (
                patch("subprocess.run", return_value=data),
                self.assertRaises(ValueError),
            ):
                evidence.scanner(tool, evidence.DEMO)

    def test_detect_missing_duplicate_or_shifted_observations(self):
        for actual in [[], [(113, 4), (113, 4)], [(113, 5)]]:
            with (
                patch("evidence.scanner", side_effect=[[(113, 4)], actual]),
                self.assertRaisesRegex(ValueError, "ruff"),
            ):
                evidence.inspect_file("fixture.py", evidence.DEMO, [(113, 4)])

    def test_ambiguous_source_fails_closed(self):
        with (
            patch("evidence.scanner", return_value=[(113, 1)]),
            self.assertRaisesRegex(ValueError, "unambiguous"),
        ):
            evidence.inspect_file("fixture.py", b"outer(inner())", [(113, 1)])


HTTP = evidence.Site("web.py", 1, "mock_request()", ((113, 1), (501, 2)))
SQL = evidence.Site("db.py", 9, "mock_query()", ((608, 10),))


def verdict(*readings):
    return review.Verdict(
        readings=[review.Reading(site=s.identifier, patterns=p) for s, p in readings]
    )


class ModelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        manifest = {s.path: ("unused", list(s.alerts)) for s in (HTTP, SQL)}
        self.enterContext(patch("review.TARGETS", manifest))

    def test_report_requires_known_locations(self):
        outside = evidence.Site("other", 1, "mock_request()", HTTP.alerts)
        for site in (
            outside,
            evidence.Site("web.py", 1, "mock_request()", ((113, 9),)),
        ):
            with self.assertRaisesRegex(ValueError, "Unknown location"):
                review.report([site], True, {site.identifier: {"missing_timeout"}})
        with self.assertRaises(ValueError):
            review.report([HTTP], False, {HTTP.identifier: {"missing_timeout"}})
        with self.assertRaises(ValueError):
            review.report([HTTP], True, {})

    def test_reject_invented_evidence(self):
        bad = verdict((SQL, []))
        repeated = verdict((HTTP, []), (HTTP, []))
        repeated_tag = verdict((HTTP, ["missing_timeout", "missing_timeout"]))
        for result in (bad, repeated, repeated_tag, verdict()):
            with self.assertRaises(ValueError):
                review.checked(result, [HTTP])

    def test_no_free_text_actions(self):
        with self.assertRaises(ValidationError):
            verdict((HTTP, ["arbitrary instruction"]))
        with self.assertRaises(ValidationError):
            review.Reading.model_validate(
                {"site": HTTP.identifier, "patterns": [], "action": "anything"}
            )

    async def test_independent_review_and_partial_agreement(self):
        results = [
            verdict((HTTP, ["missing_timeout", "disabled_verification"])),
            verdict((SQL, ["assembled_sql"])),
            verdict((SQL, []), (HTTP, ["missing_timeout", "assembled_sql"])),
        ]
        sites = [HTTP, SQL]
        with patch(
            "review.Runner.run",
            side_effect=[SimpleNamespace(final_output=v) for v in results],
        ) as run:
            agreement = await review.compare("offline", sites)
        self.assertEqual(run.await_count, 3)
        for call, count in zip(run.await_args_list, [1, 1, 2], strict=True):
            agent, packet = call.args
            self.assertEqual(agent.tools, [])
            self.assertFalse(agent.model_settings.store)
            self.assertTrue(call.kwargs["run_config"].tracing_disabled)
            self.assertEqual(call.kwargs["max_turns"], 1)
            self.assertEqual(len(json.loads(packet)), count)
            for item in json.loads(packet):
                self.assertEqual(set(item), {"site", "call"})
        out = review.report(sites, True, agreement)
        self.assertEqual(
            [x["status"] for x in out["observations"]],
            ["corroborated", "manual_review", "manual_review"],
        )
        goal = out["suggested_goal"]
        self.assertIn("web.py#L1 (missing_timeout)", goal)
        self.assertNotIn(HTTP.call, goal)
        self.assertNotIn("db.py", goal)
        self.assertNotIn("assembled_sql", goal)
        self.assertIn(evidence.REVISION, goal)

    def test_disagreement_cannot_trigger_a_handoff(self):
        out = review.report([SQL], True, {SQL.identifier: set()})
        self.assertIsNone(out["suggested_goal"])
        self.assertEqual(out["observations"][0]["status"], "manual_review")

    def test_missing_credentials_and_unknown_flags_stop_before_download(self):
        for args in [["--live"], ["--li"], ["--scan", "--live"]]:
            with (
                patch("sys.argv", ["review.py", *args]),
                patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
                patch("review.collect") as collect,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                review.main()
            collect.assert_not_called()

    def test_timeout_does_not_print_a_partial_result(self):
        out = io.StringIO()
        with (
            patch("sys.argv", ["review.py", "--scan"]),
            patch("evidence.download", return_value=evidence.DEMO),
            patch(
                "subprocess.run", side_effect=subprocess.TimeoutExpired("scanner", 30)
            ),
            contextlib.redirect_stdout(out),
            self.assertRaisesRegex(SystemExit, "Review incomplete"),
        ):
            review.main()
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
