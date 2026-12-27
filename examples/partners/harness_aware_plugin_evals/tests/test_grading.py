"""Policy tests and replays. No network or API key required."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from codex_plugin import parse_events
from grading import (
    CASES,
    HERE,
    RECORDINGS,
    Trace,
    check_resolver,
    codex_trace,
    grade,
    load_cases,
    recorded,
    replay,
)


class CaseLoadingTests(unittest.TestCase):
    def test_duplicate_cannot_reuse_a_recording_or_overwrite_a_live_result(self):
        for query in (CASES[0]["query"], "A different question"):
            duplicate = {**CASES[0], "query": query}
            with self.subTest(query=query), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "cases.json"
                path.write_text(json.dumps([duplicate, *CASES]), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "unique"):
                    load_cases(path)

    def test_cases_need_nonblank_names(self):
        for invalid in ([], {}, [None], [{}], [{"name": 1}], [{"name": "  "}]):
            with self.subTest(cases=invalid), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "cases.json"
                path.write_text(json.dumps(invalid), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_cases(path)


class GradingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = replay("standalone")

    def setUp(self):
        self.case = CASES[0]
        self.trace = copy.deepcopy(self.saved[self.case["name"]])
        self.fetch = self.trace.calls[1]

    def test_five_direct_cases_and_distinct_topics(self):
        self.assertEqual(len({c["name"] for c in CASES}), 5)
        for case in CASES:
            with self.subTest(name=case["name"]):
                self.assertTrue(check_resolver(case))
                self.assertEqual(grade(case, self.saved[case["name"]]), "PASS")

    def test_replay_exposes_only_the_two_unexpected_fetches(self):
        for label in RECORDINGS:
            traces = replay(label)
            failures = {
                c["name"]: v
                for c in CASES
                if (v := grade(c, traces[c["name"]])) != "PASS"
            }
            expected = (
                {
                    "consumer-price-index": "unexpected fetch",
                    "employment-ambiguous": "unexpected fetch",
                }
                if label == "codex"
                else {}
            )
            self.assertEqual(failures, expected)

    def test_wrong_series_cannot_pass_on_a_plausible_answer(self):
        self.fetch["arguments"]["series_ids"] = ["LNU04000000"]
        self.assertEqual(grade(self.case, self.trace), "unexpected fetch")

    def test_observations_must_match_the_requested_series(self):
        for change in (
            {"data": []},
            {"series_id": "LNU04000000"},
            {"error": "unknown series"},
            {"data": [{"value": "99.9"}]},
        ):
            with self.subTest(change=change):
                trace = copy.deepcopy(self.trace)
                trace.calls[1]["result"]["data"][0].update(change)
                self.assertEqual(
                    grade(self.case, trace), "missing or incorrect observations"
                )

    def test_resolve_cannot_follow_fetch_or_be_omitted(self):
        self.trace.calls.reverse()
        self.assertEqual(grade(self.case, self.trace), "unexpected fetch")
        self.trace.calls.pop()
        self.assertEqual(grade(self.case, self.trace), "unexpected fetch")

    def test_wrong_top_candidate_in_resolver_response(self):
        self.trace.calls[0]["result"]["results"][0]["candidates"].reverse()
        self.assertNotEqual(grade(self.case, self.trace), "PASS")

    def test_missing_duplicate_and_unrecognized_calls(self):
        for tail in (
            [],
            [self.fetch, self.fetch],
            [self.fetch, {"name": "other", "arguments": {}, "result": {}}],
        ):
            trace = Trace([self.trace.calls[0], *tail], "Done", True)
            self.assertNotEqual(grade(self.case, trace), "PASS")

    def test_gap_requires_a_relevant_successful_lookup(self):
        gap = CASES[3]
        trace = copy.deepcopy(self.saved[gap["name"]])
        trace.calls[0]["arguments"]["indicators"][0]["indicator"] = "weather"
        trace.calls[0]["result"]["results"][0]["indicator"] = "weather"
        self.assertNotEqual(grade(gap, trace), "PASS")
        self.assertNotEqual(grade(gap, Trace([], "Unavailable", True)), "PASS")

    def test_tie_cannot_be_silently_narrowed(self):
        self.assertNotEqual(
            grade(CASES[4], Trace([self.trace.calls[0]], "Which?", True)), "PASS"
        )

    def test_unfinished_or_blank(self):
        for answer, done in [("", True), ("  ", True), ("Resolved", False)]:
            self.assertEqual(
                grade(self.case, Trace(self.trace.calls, answer, done)),
                "no completed answer",
            )

    def test_mismatched_duplicate_or_missing_recording(self):
        rows = json.loads((HERE / "data/l2-trace.json").read_text(encoding="utf-8"))[
            "results"
        ]["results"]
        for bad in (
            rows[1:],
            rows + [rows[0]],
            [{**rows[0], "vars": {"query": "other"}}, *rows[1:]],
        ):
            with self.assertRaises(ValueError):
                recorded("standalone", bad)
        rows[0]["response"]["error"] = "transport failure"
        with self.assertRaises(ValueError):
            recorded("standalone", rows)

    def test_failed_or_foreign_tool_cannot_satisfy_resolution(self):
        item = {
            "type": "mcp_tool_call",
            "server": "bls-mcp",
            "status": "completed",
            "tool": "resolve",
            "arguments": {},
            "result": {"structured_content": {}},
        }
        for change in (
            {"server": "other"},
            {"error": {"message": "failure"}},
            {"status": "failed"},
            {"result": {"is_error": True}},
        ):
            with self.assertRaises(ValueError):
                codex_trace([{**item, **change}], "Done")

    def test_preamble_is_not_an_answer_after_a_tool_call(self):
        preamble = {"type": "agent_message", "text": "Looking up this series"}
        lookup = self.trace.calls[0]
        item = {
            "type": "mcp_tool_call",
            "server": "bls-mcp",
            "tool": "resolve",
            "status": "completed",
            "arguments": lookup["arguments"],
            "result": {"structured_content": lookup["result"]},
        }
        events = [{"type": "item.completed", "item": x} for x in (preamble, item)]
        done = {"type": "turn.completed"}
        with self.assertRaisesRegex(RuntimeError, "Missing final"):
            parse_events([*events, done])
        answer = {"type": "agent_message", "text": "One match"}
        self.assertEqual(
            parse_events(
                [*events, {"type": "item.completed", "item": answer}, done]
            ).answer,
            "One match",
        )

    def test_codex_requires_completed_turn_and_final_answer(self):
        event = {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": "ok", "phase": "final_answer"},
        }
        done = {"type": "turn.completed"}
        for events in (
            [event],
            [{"type": "error"}, event, done],
            [done],
            [
                {
                    "type": "item.completed",
                    "item": {**event["item"], "phase": "commentary"},
                },
                done,
            ],
        ):
            with self.assertRaises(RuntimeError):
                parse_events(events)
        self.assertEqual(parse_events([event, done]).answer, "ok")
