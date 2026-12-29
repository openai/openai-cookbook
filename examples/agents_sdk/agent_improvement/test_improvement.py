"""Run the actual SDK runner and file tool against scripted, offline responses."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agents import ModelResponse, Usage
from agents.tracing import get_trace_processors
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

import collect
import loop

FILE = "board_deck.md"


def response(item):
    return ModelResponse(output=[item], usage=Usage(), response_id=None)


async def answer(*args, **kwargs):
    items = kwargs["input"]
    schema = kwargs["output_schema"].output_type
    if schema is not collect.Analysis:
        return message(review(json.loads(items[0]["content"]), schema))
    if not any(
        isinstance(i, dict) and i.get("type") == "function_call_output" for i in items
    ):
        return response(
            ResponseFunctionToolCall(
                name="read_records",
                arguments=json.dumps({"files": [FILE]}),
                call_id="lookup",
                type="function_call",
            )
        )
    result = collect.Analysis(
        summary="Eleven months of runway",
        investment_memo="Investigate financing.",
        risks=[],
        open_questions=["How much cash?"],
        citations=[collect.Evidence(claim="11 months", sources=[FILE])],
    )
    return message(result)


def message(result):
    text = ResponseOutputText(
        text=result.model_dump_json(), annotations=[], type="output_text"
    )
    return response(
        ResponseOutputMessage(
            id="reply",
            type="message",
            role="assistant",
            status="completed",
            content=[text],
        )
    )


def review(data, schema):
    if schema is collect.Critique:
        assert "review" not in data
        return schema(observations=["Check the board figure."])
    if schema is collect.Evaluation:
        return schema(
            rubric=data["review"]["summary"],
            required_sources=[FILE],
            pass_example="11 months",
            fail_example="13 months",
        )
    return schema(passed="11 months" in data["rubric"], reason="Checked runway")


class ImprovementTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "run"

    def test_published_excerpts_and_rerun(self):
        with patch.object(collect, "collect", side_effect=AssertionError):
            loop.run(self.out)
            with self.assertRaises(FileExistsError):
                loop.run(self.out)
        rows = loop.read(self.out / "runs.json")
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r["passed"] for r in rows))
        self.assertIn("validators", (self.out / "codex_handoff.md").read_text())
        self.assertIsNone(rows[-1]["observations"])

    def test_residual_depends_on_evidence(self):
        docs, _ = loop.inputs()
        self.assertEqual(tuple(map(str, loop.revenue_gap(docs))), ("6.1", "2.2"))
        docs[FILE] = docs[FILE].replace("43.0M", "40.8M")
        self.assertEqual(loop.revenue_gap(docs)[1], 0)

    def test_duplicate_saved_id_stops_handoff(self):
        rows, config, spans = loop.replay()
        rows[-1]["trace_id"] = rows[0]["trace_id"]
        with (
            patch.object(loop, "replay", return_value=(rows, config, spans)),
            self.assertRaises(ValueError),
        ):
            loop.run(self.out)
        self.assertFalse((self.out / "codex_handoff.md").exists())

    def test_missing_note_before_paid_calls(self):
        with (
            patch.object(loop, "read", return_value={}),
            patch.object(collect, "collect") as live,
            self.assertRaises(ValueError),
        ):
            loop.run(self.out, True)
        live.assert_not_called()

    def test_model_defaults_and_inheritance(self):
        with patch.dict(os.environ, clear=True):
            self.assertEqual(set(collect.role_models().values()), {"gpt-6.3-astra"})
            os.environ["OPENAI_ANALYSIS_MODEL"] = "reviewer"
            self.assertEqual(
                collect.role_models(),
                {
                    "agent": "gpt-6.3-astra",
                    "analysis": "reviewer",
                    "eval_generation": "reviewer",
                    "judge": "reviewer",
                    "halo": "reviewer",
                },
            )

    def test_empty_model_stops_before_paid_calls(self):
        with (
            patch.dict(os.environ, OPENAI_JUDGE_MODEL="  "),
            patch("collect.AsyncOpenAI") as client,
            patch.object(collect, "check_cli"),
            self.assertRaisesRegex(ValueError, "OPENAI_JUDGE_MODEL"),
        ):
            loop.run(self.out, True)
        client.assert_not_called()

    def test_mismatched_frozen_question_before_paid_calls(self):
        frozen = self.out.parent / "suite.json"
        loop.write(frozen, {case: {"question": "another task"} for case in loop.CASES})
        with patch.object(collect, "check_cli") as live, self.assertRaises(ValueError):
            loop.run(self.out, True, frozen)
        live.assert_not_called()

    def test_model_cannot_supply_promptfoo_configuration(self):
        rule = collect.Evaluation(
            rubric="{{env.API_KEY}}",
            required_sources=["file://unsafe"],
            pass_example="supported",
            fail_example="unsupported",
        )
        with self.assertRaises(ValueError):
            collect.validate_rule(rule, {FILE: "data"})

    def test_real_sdk_with_scripted_model(self):
        def check(out, tests):
            return {
                test["metadata"]["eval_id"]: all(
                    a["value"] in test["vars"]["signals"].split()
                    for a in test["assert"]
                )
                for test in tests
            }

        calls = []

        async def record_model(model, *args, **kwargs):
            calls.append(model.model)
            return await answer(*args, **kwargs)

        previous = get_trace_processors()
        with (
            patch.dict(
                os.environ,
                OPENAI_AGENT_MODEL="analyst",
                OPENAI_ANALYSIS_MODEL="reviewer",
                OPENAI_EVAL_GENERATION_MODEL="writer",
                OPENAI_JUDGE_MODEL="grader",
                OPENAI_HALO_MODEL="optimizer",
            ),
            patch("collect.AsyncOpenAI"),
            patch.object(collect.OpenAIResponsesModel, "get_response", record_model),
            patch.object(collect, "check_cli"),
            patch.object(collect, "run_checks", side_effect=check),
        ):
            loop.run(self.out, True)
            self.assertEqual(
                calls,
                ["analyst", "analyst", "reviewer", "writer", "grader"]
                * len(loop.CASES),
            )
            rows = loop.read(self.out / "runs.json")
            self.assertEqual(
                [r["passed"] for r in rows], [True, False, False, False, False]
            )
            self.assertEqual(rows[0]["review"]["summary"], rows[0]["test"]["rubric"])
            self.assertEqual(len(list((self.out / loop.CASES[0]).iterdir())), 6)
            spans = [
                json.loads(line)
                for line in (self.out / "halo_optimization_context.jsonl")
                .read_text()
                .splitlines()
            ]
            self.assertEqual(
                {s["trace_id"] for s in spans if s["name"] == "sdk.function"},
                {row["trace_id"] for row in rows},
            )
            self.assertFalse((self.out / "codex_handoff.md").exists())
            docs, notes = loop.inputs()
            (config,) = [s for s in spans if s["name"] == "harness.config"]
            self.assertEqual(
                json.loads(config["attributes"]["output.value"])["models"],
                collect.role_models(),
            )
            self.assertEqual(
                json.loads(config["attributes"]["output.value"])["manifest"], list(docs)
            )
            sources = [s for s in spans if s["name"] == "source.record"]
            self.assertEqual(len(sources), len(docs))
            exported = {}
            for source in sources:
                self.assertEqual(source["trace_id"], config["trace_id"])
                self.assertEqual(source["parent_span_id"], config["span_id"])
                record = json.loads(source["attributes"]["output.value"])
                exported[record["filename"]] = record["content"]
            self.assertEqual(exported, docs)
            reviewed = [
                json.loads(s["attributes"]["output.value"])
                for s in spans
                if s["name"] == "reviewed_run"
            ]
            self.assertEqual([r["read"] for r in reviewed], [[FILE]] * len(rows))
            notes[loop.CASES[0]]["summary"] = "Check the unreconciled amount."
            changed = self.out.parent / "changed"
            with patch.object(loop, "inputs", return_value=(docs, notes)):
                loop.run(changed, True)
            self.assertNotEqual(
                loop.read(changed / "suite.json"), loop.read(self.out / "suite.json")
            )
            retest = self.out.parent / "retest"
            calls.clear()
            os.environ["OPENAI_AGENT_MODEL"] = "alternate"
            with patch.object(loop, "inputs", return_value=(docs, notes)):
                loop.run(retest, True, self.out / "suite.json")
            self.assertEqual(
                calls,
                ["alternate", "alternate", "reviewer", "grader"] * len(loop.CASES),
            )
            self.assertEqual(
                loop.read(self.out / "suite.json"), loop.read(retest / "suite.json")
            )
        self.assertEqual(get_trace_processors(), previous)
