"""Exercise the real runner and compaction session with offline model replies."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents import ModelResponse, Usage
from agents.tracing.provider import DefaultTraceProvider
from openai.types.responses import ResponseOutputMessage, ResponseOutputText

import evidence_review as app


def example_memo():
    return app.Memo.model_validate_json((app.HERE / "example_memo.json").read_bytes())


def response(text):
    message = ResponseOutputMessage(
        id="msg_demo",
        type="message",
        role="assistant",
        status="completed",
        content=[ResponseOutputText(type="output_text", text=text, annotations=[])],
    )
    return ModelResponse(output=[message], usage=Usage(), response_id=None)


class CheckpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Keep the SDK from creating its default HTTP trace exporter in offline tests.
        self.enterContext(
            patch("agents.tracing.setup.GLOBAL_TRACE_PROVIDER", DefaultTraceProvider())
        )
        self.preference = app.Preference(layout="questions_first")
        self.docs = app.load_documents()
        self.compact = AsyncMock(
            return_value=SimpleNamespace(
                output=[
                    {"type": "compaction", "encrypted_content": "checkpoint-fixture"}
                ]
            )
        )
        self.client = SimpleNamespace(responses=SimpleNamespace(compact=self.compact))
        model = patch.object(app.OpenAIResponsesModel, "get_response")
        self.get_response = model.start()
        self.addCleanup(model.stop)
        self.get_response.side_effect = [
            response("Initial observations"),
            response("Clarification"),
            response(example_memo().model_dump_json()),
        ]

    async def test_compact_before_final_batch(self):
        memo, checkpoint = await app.review_batches(
            self.client, self.docs, self.preference
        )
        self.assertEqual(memo, example_memo())
        self.assertEqual(checkpoint, {"items_before": 4, "items_after": 1})
        self.compact.assert_awaited_once()
        compact = self.compact.await_args.kwargs
        self.assertEqual(compact["model"], app.MODEL)
        self.assertNotIn("previous_response_id", compact)
        history = json.dumps(compact["input"])
        self.assertIn("ACME-B1-001", history)
        self.assertIn("ACME-B2-001", history)
        self.assertNotIn("ACME-B3-001", history)
        first, second, last = [c.kwargs for c in self.get_response.await_args_list]
        self.assertNotIn("ACME-B2-", json.dumps(first["input"]))
        self.assertIn("ACME-B2-002", json.dumps(second["input"]))
        final_input = json.dumps(last["input"])
        self.assertIn("checkpoint-fixture", final_input)
        self.assertIn("ACME-B3-001", final_input)
        self.assertNotIn("ACME-B1-", final_input)
        self.assertIn("self-contained open question", last["system_instructions"])
        for call in (first, second, last):
            self.assertFalse(call["model_settings"].store)
            self.assertFalse(call["tools"])

    async def test_missing_compaction_stops_final_review(self):
        self.compact.return_value = SimpleNamespace(
            output=[{"type": "compaction", "encrypted_content": ""}]
        )
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            await app.review_batches(self.client, self.docs, self.preference)
        self.assertEqual(self.get_response.await_count, 2)

    async def test_checkpoint_failure_stops_final_review(self):
        self.compact.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await app.review_batches(self.client, self.docs, self.preference)
        self.assertEqual(self.get_response.await_count, 2)

    async def test_blank_notes_stop_before_compaction(self):
        self.get_response.side_effect = [response("   ")]
        with self.assertRaisesRegex(ValueError, "usable"):
            await app.review_batches(self.client, self.docs, self.preference)
        self.compact.assert_not_awaited()


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.memo = example_memo()
        self.preference = app.Preference(layout="questions_first")
        self.documents = app.load_documents()

    def check(self):
        return app.checked_memo(self.memo, self.documents, self.preference)

    def test_reordering_preserves_citations(self):
        questions = self.check()["sections"]
        self.preference = app.Preference(layout="chronological")
        ordered = self.check()["sections"]
        self.assertEqual(questions[0]["section"], "open_question")
        self.assertEqual(ordered[0]["section"], "policy")
        self.assertCountEqual(questions, ordered)
        self.assertEqual({x["source"] for x in questions}, set(self.documents))

    def test_wrong_source(self):
        self.memo.clarification.source = self.memo.policy.source
        with self.assertRaises(ValueError):
            self.check()

    def test_quote_must_be_from_source(self):
        for quote in [
            "",
            "  ",
            self.memo.clarification.quote,
            "both approvals complete",
        ]:
            self.memo.policy.quote = quote
            with self.subTest(quote=quote), self.assertRaises(ValueError):
                self.check()

    def test_empty_assessment(self):
        self.memo.policy.assessment = "  "
        with self.assertRaises(ValueError):
            self.check()

    def test_unknown_is_not_a_negative_finding(self):
        for result in ["confirmed", "ruled_out"]:
            self.memo.subsequent_review = result
            with self.assertRaises(ValueError):
                self.check()

    def test_release_status(self):
        self.memo.finance_approval_at_release = "approved"
        with self.assertRaises(ValueError):
            self.check()


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        client = patch.object(
            app, "AsyncOpenAI", side_effect=AssertionError("unexpected API call")
        )
        client.start()
        self.addCleanup(client.stop)

    def test_offline_commands(self):
        with redirect_stdout(io.StringIO()):
            app.main(["remember", "--out", str(self.root / "memory")])
            saved = self.root / "memory/preference.json"
            self.assertEqual(
                json.loads(saved.read_bytes()), {"layout": "questions_first"}
            )
            app.main(
                ["review", "--preference", str(saved), "--out", str(self.root / "case")]
            )
        result = json.loads((self.root / "case/review.json").read_bytes())
        self.assertEqual(result["status"], "review_required")
        self.assertIsNone(result["checkpoint"])
        self.assertIsNone(result["model"])
        self.assertEqual(result["memo"]["sections"][0]["section"], "open_question")

    def test_reject_free_form_memory_before_payment(self):
        source = self.root / "preference.json"
        for i, data in enumerate(
            [
                {"layout": "questions_first", "case": "private case"},
                {"layout": "private case"},
            ]
        ):
            source.write_text(json.dumps(data), encoding="utf-8")
            errors = io.StringIO()
            with redirect_stderr(errors), self.assertRaises(SystemExit):
                app.main(
                    [
                        "review",
                        "--live",
                        "--preference",
                        str(source),
                        "--out",
                        str(self.root / str(i)),
                    ]
                )
            self.assertNotIn("private case", errors.getvalue())
            self.assertFalse((self.root / str(i) / "review.json").exists())

    def test_missing_document_before_payment(self):
        data = app.load_documents()
        del data["ACME-B3-001"]
        (self.root / "documents.json").write_text(json.dumps(data), encoding="utf-8")
        saved = self.root / "preference.json"
        saved.write_text('{"layout":"chronological"}', encoding="utf-8")
        errors = io.StringIO()
        with (
            patch.object(app, "HERE", self.root),
            redirect_stderr(errors),
            self.assertRaises(SystemExit),
        ):
            app.main(
                [
                    "review",
                    "--live",
                    "--preference",
                    str(saved),
                    "--out",
                    str(self.root / "case"),
                ]
            )
        self.assertIn("Restore all five documents", errors.getvalue())
        self.assertFalse((self.root / "case/review.json").exists())

    def test_api_error_keeps_body_private(self):
        errors = io.StringIO()
        with (
            patch.object(
                app, "AsyncOpenAI", side_effect=app.OpenAIError("private body")
            ),
            redirect_stderr(errors),
            self.assertRaises(SystemExit),
        ):
            app.main(["remember", "--live", "--out", str(self.root / "live")])
        self.assertIn("Agent request failed", errors.getvalue())
        self.assertNotIn("private body", errors.getvalue())

    def test_existing_output_directory(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            app.main(["remember", "--live", "--out", str(self.root)])
