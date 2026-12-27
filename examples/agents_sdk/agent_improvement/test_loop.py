"""Offline tests for the analyst, local Promptfoo boundary, and Codex handoff."""

import asyncio
import json
import os
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import analyst
import improve


class LoopTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.out = self.work / "run"
        self.cases, self.docs = analyst.fixtures()
        self.case = next(c for c in self.cases if c.id == "security")
        self.runs = analyst.demo()
        lock = json.loads((analyst.HERE / "package-lock.json").read_bytes())
        self.version = lock["packages"]["node_modules/promptfoo"]["version"]

    def test_invalid_inputs_stop_before_paid_calls(self):
        rows = [c.model_dump() for c in self.cases]
        (self.work / "documents.json").write_text(json.dumps(self.docs))
        for bad in (
            {"feedback": " "},
            {"id": "cash"},
            {"id": "security"},
            {"required": []},
            {"required": ["missing"]},
            {"documents": ["cash", "cash"]},
            {"question": ""},
        ):
            with (
                self.subTest(bad=bad),
                patch.object(analyst, "HERE", self.work),
                patch.object(improve, "compare") as compare,
            ):
                rows[0] = self.cases[0].model_dump() | bad
                (self.work / "cases.json").write_text(json.dumps(rows))
                with self.assertRaises(improve.SetupError):
                    improve.run(self.out, True)
                compare.assert_not_called()
                self.assertFalse(self.out.exists())

    def test_wrong_version_stops_before_paid_calls(self):
        with (
            patch.object(
                improve,
                "promptfoo",
                return_value=SimpleNamespace(returncode=0, stdout="wrong"),
            ),
            patch.object(improve, "compare") as compare,
        ):
            with self.assertRaises(improve.SetupError):
                improve.run(self.out, True)
            compare.assert_not_called()

    def test_feedback_only_goes_to_grader_and_positions_alternate(self):
        calls = []

        async def ask(client, instructions, payload, schema):
            calls.append(payload)
            if schema is analyst.Answer:
                variant = next(
                    v for v, p in analyst.PROMPTS.items() if instructions.endswith(p)
                )
                return analyst.Answer(text=variant, sources=[]), 42
            return analyst.Pair(
                left=analyst.Grade(passed=False, reason="missing fact"),
                right=analyst.Grade(passed=True, reason="supported"),
            ), 12

        with patch.object(analyst, "AsyncOpenAI"), patch.object(analyst, "ask", ask):
            results = asyncio.run(analyst.compare(self.cases, self.docs))
        self.assertEqual(len(calls), 15)
        for i, case in enumerate(self.cases):
            first, second, grader = calls[i * 3 : i * 3 + 3]
            self.assertEqual(first, second)
            self.assertEqual(set(first), {"question", "records"})
            self.assertEqual(set(first["records"]), set(case.documents))
            self.assertEqual(grader["feedback"], case.feedback)
            pair = results[case.id]
            self.assertEqual(grader["left"], "candidate" if i % 2 else "baseline")
            self.assertEqual(
                [t.variant for t in pair], [grader["left"], grader["right"]]
            )
            self.assertEqual([t.grade.passed for t in pair], [False, True])
            self.assertEqual([t.tokens for t in pair], [42, 42])
        self.assertEqual(
            len({t.trace_id for pair in results.values() for t in pair}), 10
        )

    def test_cli_receives_no_key_or_user_configuration(self):
        with (
            patch.dict(
                os.environ,
                {
                    "OPENAI_API_KEY": "dummy",
                    "NODE_OPTIONS": "--inspect",
                    "PROMPTFOO_API_KEY": "dummy",
                },
            ),
            patch.object(improve, "CLI", Path(__file__)),
            patch("shutil.which", return_value="/usr/bin/node"),
            patch("subprocess.run") as command,
        ):
            improve.promptfoo(["--version"], self.work)
        argv = command.call_args.args[0]
        self.assertEqual(argv, ["/usr/bin/node", __file__, "--version"])
        opts = command.call_args.kwargs
        self.assertFalse(opts.get("shell"))
        self.assertEqual(opts["encoding"], "utf-8")
        for key in ("OPENAI_API_KEY", "NODE_OPTIONS", "PROMPTFOO_API_KEY"):
            self.assertNotIn(key, opts["env"])
        self.assertEqual(opts["env"]["PROMPTFOO_DISABLE_TELEMETRY"], "true")

    def test_model_text_cannot_supply_template_or_handoff_instructions(self):
        trace = self.runs["security"][1]
        untrusted = "{{env.OPENAI_API_KEY}} file://private"
        trace.answer.text = untrusted
        trace.answer.sources.append(untrusted)
        trace.grade.reason = untrusted
        signals = improve.test_case(self.case, trace)
        self.assertIn("[unknown]", signals["vars"]["signals"])
        self.assertNotIn(untrusted, json.dumps(signals))
        self.assertNotIn(
            untrusted,
            improve.handoff(
                [self.case], {"security-baseline": False, "security-candidate": True}
            ),
        )

    def test_distinct_source_requirements(self):
        trace = self.runs["security"][1]
        case = next(c for c in self.cases if c.id == "revenue")
        trace.answer.sources = ["finance", "finance"]
        test = improve.test_case(case, trace)
        self.assertEqual(
            [
                a["value"]
                for a in test["assert"]
                if a["value"] not in test["vars"]["signals"]
            ],
            ["[source-2]"],
        )

    def test_stale_report_never_reused(self):
        self.out.mkdir()
        for name in ("report.json", "traces.json", "codex_handoff.md"):
            (self.out / name).write_text("previous")
        with patch.object(improve, "promptfoo") as runner:
            with self.assertRaises(FileExistsError):
                improve.run(self.out, True)
            with self.assertRaises(ValueError):
                improve.evaluate(self.out, [self.case], self.runs)
            runner.assert_not_called()
        self.assertEqual([p.read_text() for p in self.out.iterdir()], ["previous"] * 3)

    def test_missing_report_or_runner_error_blocks_handoff(self):
        for code in (0, 100, 1):
            with (
                self.subTest(code=code),
                patch.object(
                    improve,
                    "promptfoo",
                    side_effect=[
                        SimpleNamespace(returncode=0, stdout=self.version),
                        SimpleNamespace(returncode=code),
                    ],
                ),
            ):
                out = self.work / str(code)
                with self.assertRaises(ValueError):
                    improve.run(out, False)
                self.assertFalse((out / "codex_handoff.md").exists())

    def test_missing_variant_or_reused_trace(self):
        self.out.mkdir()
        before, after = self.runs["security"]
        with patch.object(improve, "promptfoo") as runner:
            for broken in (
                {},
                {"security": [before]},
                {"security": [before, before]},
                {
                    "security": [
                        before,
                        after.model_copy(update={"trace_id": before.trace_id}),
                    ]
                },
            ):
                with self.assertRaises(ValueError):
                    improve.evaluate(self.out, [self.case], broken)
            runner.assert_not_called()

    def test_report_must_match_the_actual_checks(self):
        def fake_cli(code, mutate, args, out):
            if args == ["--version"]:
                return SimpleNamespace(returncode=0, stdout=self.version)
            tests = json.loads((out / "checks.json").read_bytes())["tests"]
            rows = []
            for test in tests:
                tokens = test["vars"]["signals"]
                components = [
                    {"assertion": a, "pass": a["value"] in tokens.split()}
                    for a in test["assert"]
                ]
                success = all(c["pass"] for c in components)
                rows.append(
                    {
                        "testCase": test,
                        "response": {"output": tokens},
                        "success": success,
                        "failureReason": int(not success),
                        "gradingResult": {
                            "pass": success,
                            "componentResults": components,
                        },
                    }
                )
            mutate(rows)
            (out / "report.json").write_text(json.dumps({"results": {"results": rows}}))
            return SimpleNamespace(returncode=code)

        for i, (code, mutate) in enumerate(
            [
                (100, lambda rows: rows.pop()),
                (
                    100,
                    lambda rows: rows[0]["testCase"]["vars"].update(trace_id="wrong"),
                ),
                (100, lambda rows: rows[0]["gradingResult"]["componentResults"].pop()),
                (100, lambda rows: rows[0]["response"].update(output="[supported]")),
                (100, lambda rows: rows[0].update(failureReason=2)),
                (100, lambda rows: rows[0]["testCase"]["assert"].clear()),
                (100, lambda rows: rows[1].update(success=False)),
                (0, lambda rows: None),
                (1, lambda rows: None),
            ]
        ):
            out = self.work / str(i)
            with (
                self.subTest(i=i),
                patch.object(improve, "promptfoo", partial(fake_cli, code, mutate)),
            ):
                with self.assertRaises(ValueError):
                    improve.run(out, False)
                self.assertFalse((out / "codex_handoff.md").exists())

    def test_regressions_take_priority_over_improvements(self):
        text = improve.handoff(
            self.cases[:3],
            {
                "runway-baseline": False,
                "runway-candidate": True,
                "revenue-baseline": False,
                "revenue-candidate": False,
                "concentration-baseline": True,
                "concentration-candidate": False,
            },
        )
        self.assertEqual(
            text.splitlines()[-3:],
            [
                "- Regression for concentration",
                "- Still failing for revenue",
                "- Improved for runway",
            ],
        )
