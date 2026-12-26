"""Check replay of saved Promptfoo reports, including the legacy rubric format."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SAMPLE = Path(__file__).resolve().parent / "agent_improvement"
sys.path.insert(0, str(SAMPLE))
from replay import prepare_suite, promptfoo_summary  # noqa: E402


class ReplayTests(unittest.TestCase):
    suite = [
        {"eval_id": "concentration", "source_trace_id": "demo-1"},
        {"eval_id": "audit-status", "source_trace_id": "demo-2"},
    ]

    def setUp(self):
        self.report = SAMPLE / "demo.json"
        self.results = json.loads(self.report.read_bytes())["results"]["results"]
        self.summarize = promptfoo_summary

    def test_numeric_ids_and_duplicate_normalization(self):
        first = dict(self.suite[0], eval_id=1)
        self.assertEqual(prepare_suite([first])[0]["eval_id"], "1")
        for bad in (" ", None, "1", 1, False):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                prepare_suite([first, dict(self.suite[1], eval_id=bad)])

    def test_recorded_failure(self):
        report = self.summarize(self.report, self.suite)
        self.assertEqual(
            (report["total"], report["passed"], report["failed"]), (2, 1, 1)
        )
        self.assertIn("ongoing", report["rows"][1]["explanation"])

    def test_conflicting_lists(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(
                json.dumps(
                    {"results": {"outputs": self.results, "results": self.results}}
                )
            )
            with self.assertRaises(ValueError):
                self.summarize(path)

    def test_execution_error_is_not_a_failed_assertion(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            result = dict(self.results[1], failureReason=2, error="HTTP 429")
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "execution error"):
                self.summarize(path)
            result.update(failureReason=1, error="Failed assertion")
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_incomplete_rubric_is_not_an_agent_failure(self):
        result = self.results[1]
        result["failureReason"] = 1
        result["testCase"]["assert"] = [{"type": "llm-rubric"}]
        grade = result["gradingResult"]["componentResults"][0]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                self.summarize(path)
            grade["metadata"] = {"renderedGradingPrompt": "Synthetic rubric"}
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_each_rubric_needs_its_own_grade(self):
        result = self.results[1]
        result.update(failureReason=1, error="HTTP 429")
        result["testCase"]["assert"] = [
            {"type": "llm-rubric"},
            {"type": "contains"},
            {"type": "llm-rubric"},
        ]
        completed = {"pass": True, "metadata": {"renderedGradingPrompt": "Graded"}}
        literal = {"pass": True, "assertion": {"type": "contains"}}
        outage = {"pass": False, "reason": "HTTP 429"}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            for grades in (
                [completed, literal, {"metadata": completed["metadata"]}],
                [completed, literal, {**completed, "pass": None}],
                [completed, literal, {**completed, "pass": "false"}],
                [completed, literal, outage],
                [outage, literal, completed],
                [completed, literal],
                [completed, completed, outage],
            ):
                with self.subTest(grades=grades):
                    result["gradingResult"]["componentResults"] = grades
                    path.write_text(json.dumps({"results": {"results": [result]}}))
                    with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                        self.summarize(path)
            result["gradingResult"]["componentResults"] = [
                completed,
                literal,
                {**completed, "pass": False, "reason": "Missing citation"},
            ]
            result["error"] = "Missing citation"
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_aggregate_verdict_cannot_stand_in_for_one_of_several_checks(self):
        result = self.results[1]
        checks = [{"type": "llm-rubric"}, {"type": "contains"}]
        result["testCase"]["assert"] = checks
        aggregate = {"pass": False, "metadata": {"renderedGradingPrompt": "Aggregate"}}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            for partial in (
                {},
                {"componentResults": []},
                {"componentResults": [aggregate]},
            ):
                result["gradingResult"] = {**aggregate, **partial}
                path.write_text(json.dumps({"results": {"results": [result]}}))
                with (
                    self.subTest(partial=partial),
                    self.assertRaisesRegex(ValueError, "rubric grade"),
                ):
                    self.summarize(path)
            result["testCase"]["assert"] = checks[:1]
            result["gradingResult"] = aggregate
            path.write_text(json.dumps({"results": {"results": [result]}}))
            self.assertEqual(self.summarize(path)["failed"], 1)

    def test_rubric_known_only_from_suite_or_component(self):
        result = self.results[1]
        result.update(failureReason=1, error="HTTP 429")
        component = result["gradingResult"]["componentResults"][0]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                self.summarize(path, [dict(self.suite[1], rubric="Test")])
            component["assertion"] = {"type": "llm-rubric"}
            path.write_text(json.dumps({"results": {"results": [result]}}))
            with self.assertRaisesRegex(ValueError, "completed rubric grade"):
                self.summarize(path)

    def test_alternate_export(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps({"results": {"outputs": self.results}}))
            self.assertEqual(self.summarize(path), self.summarize(self.report))

    def test_rejects_incomplete_duplicate_mismatched_or_ambiguous_results(self):
        first, last = self.results
        wrong = dict(last, testCase=dict(last["testCase"], vars={"trace_id": "demo-1"}))
        for rows in (
            [],
            [first],
            [first, first],
            [first, wrong],
            [first, dict(last, success="false")],
        ):
            with self.subTest(rows=rows), TemporaryDirectory() as temp:
                path = Path(temp) / "result.json"
                path.write_text(json.dumps({"results": {"results": rows}}))
                with self.assertRaises(ValueError):
                    self.summarize(path, self.suite)


if __name__ == "__main__":
    unittest.main()
