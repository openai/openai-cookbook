"""Run the meeting example without API access."""

import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import brief


class MeetingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "transcript.json"
        self.source = json.loads(brief.DEMO.read_bytes())
        self.turns = self.source["segments"]
        self.save()
        self.out = self.root / "results"
        self.result = self.out / "brief.json"
        mock = patch.object(brief, "OpenAI")
        self.factory = mock.start()
        self.addCleanup(mock.stop)
        client = self.factory.return_value.__enter__.return_value
        self.parse = client.responses.parse
        self.parse.return_value = SimpleNamespace(
            status="completed", output_parsed=brief.demo_brief()
        )

    def save(self):
        self.path.write_text(json.dumps(self.source), encoding="utf-8")

    def run_live(self, out=None):
        with redirect_stdout(io.StringIO()):
            brief.main(["--live", str(self.path), "--out", str(out or self.out)])

    def rejected(self):
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as caught:
            self.run_live()
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(self.result.exists())
        return errors.getvalue()

    def test_offline_demo(self):
        with redirect_stdout(io.StringIO()):
            brief.main(["--out", str(self.out)])
        self.factory.assert_not_called()
        report = json.loads(self.result.read_bytes())
        self.assertEqual(report["status"], "review_required")
        self.assertIsNone(report["model"])
        self.assertEqual(
            report["source_sha256"], hashlib.sha256(brief.DEMO.read_bytes()).hexdigest()
        )
        actions = [n for n in report["notes"] if n["kind"] == "action"]
        self.assertEqual([n["turn"] for n in actions], [5])
        self.assertEqual(actions[0]["evidence"], self.turns[4])
        self.assertIn("send a prototype", actions[0]["evidence"]["text"])
        if os.name == "posix":
            self.assertEqual(self.out.stat().st_mode & 0o077, 0)

    def test_failed_summary_preserves_transcript(self):
        data = self.path.read_bytes()
        self.parse.side_effect = brief.OpenAIError("private API diagnostic")
        self.assertNotIn("private API diagnostic", self.rejected())
        self.assertEqual(self.path.read_bytes(), data)
        self.parse.side_effect = None
        retry = self.root / "retry"
        self.run_live(retry)
        self.assertTrue((retry / "brief.json").is_file())
        self.assertEqual(self.parse.call_count, 2)
        first, second = self.parse.call_args_list
        self.assertEqual(first, second)

    def test_citations_and_hash_use_the_transcript_read_for_each_run(self):
        first = {"speaker": "S1", "start": 0.0, "end": 2.0, "text": "Plan A"}
        second = {"speaker": "S2", "start": 3.0, "end": 6.0, "text": "Plan B"}
        original = json.dumps({**self.source, "segments": [first]}, indent=2).encode()
        replacement = json.dumps({**self.source, "segments": [second]}).encode()
        self.path.write_bytes(original)
        # Either version supports this topic. Only one supplied the evidence.
        self.parse.return_value.output_parsed = brief.Brief(
            notes=[brief.Note(kind="topic", turn=1, text="Plan")]
        )

        def replace_during_request(**_):
            self.path.write_bytes(replacement)
            return self.parse.return_value

        self.parse.side_effect = replace_during_request
        self.run_live()
        self.assertEqual(self.path.read_bytes(), replacement)
        saved = self.result.read_bytes()
        self.parse.side_effect = None
        retry = self.root / "retry"
        self.run_live(retry)
        self.assertEqual(self.result.read_bytes(), saved)

        initial_call, retry_call = self.parse.call_args_list
        for call, data, turn, output in (
            (initial_call, original, first, saved),
            (retry_call, replacement, second, (retry / "brief.json").read_bytes()),
        ):
            with self.subTest(speaker=turn["speaker"]):
                sent = json.loads(call.kwargs["input"])
                self.assertEqual(
                    sent,
                    [{"turn": 1, "speaker": turn["speaker"], "text": turn["text"]}],
                )
                report = json.loads(output)
                self.assertEqual(
                    report["source_sha256"], hashlib.sha256(data).hexdigest()
                )
                self.assertEqual(report["notes"][0]["evidence"], turn)

    def test_request_and_evidence_use_masked_turns(self):
        self.source["windows"] = [{"comment": "PRIVATE_METADATA"}]
        self.turns[1]["text"] = (
            "Our escalation notes are inconsistent. Ask alex@example.com or call "
            "(415) 555-0100, 415\u00a0555\u00a00100 or +1\u202f415\u202f555\u202f0100."
        )
        self.save()
        self.run_live()
        self.factory.assert_called_once_with(timeout=90, max_retries=0)
        self.parse.assert_called_once()
        request = self.parse.call_args.kwargs
        self.assertIs(request["store"], False)
        self.assertNotIn("temperature", request)
        self.assertEqual(request["model"], brief.MODEL)
        self.assertIs(request["text_format"], brief.Brief)
        self.assertNotIn("PRIVATE_METADATA", request["input"])
        masked = (
            "Our escalation notes are inconsistent. Ask [email] or call "
            "[phone], [phone] or [phone]."
        )
        self.assertEqual(
            json.loads(request["input"])[1],
            {"turn": 2, "speaker": "S2", "text": masked},
        )
        report = json.loads(self.result.read_bytes())
        self.assertEqual(report["notes"][0]["evidence"]["text"], masked)

    def test_masking_cannot_change_a_topic_after_matching_it(self):
        # A short prefix of this longer order number resembles a phone number.
        self.turns[0]["text"] = "Order 123456789012"
        self.save()
        self.parse.return_value.output_parsed = brief.Brief(
            notes=[brief.Note(kind="topic", turn=1, text="Order 1234567890")]
        )
        self.rejected()
        self.parse.assert_called_once()

    def test_extraction_does_not_accept_speaker_overrides(self):
        note = {"kind": "topic", "turn": 1, "text": "Overview"}
        for change in [
            {"turn": True},
            {"turn": 1.5},
            {"kind": "owner"},
            {"speaker": "S9"},
            {"quote": "Changed"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                brief.Note.model_validate({**note, **change})

    def test_unknown_or_negative_turn(self):
        segments, _ = brief.read_transcript(self.path)
        for index in (0, -1, len(segments) + 1):
            with self.subTest(turn=index), self.assertRaises(ValueError):
                brief.cite(
                    brief.Brief(
                        notes=[
                            brief.Note(
                                kind="topic", text="I will send a prototype", turn=index
                            )
                        ]
                    ),
                    segments,
                )

    def test_topic_must_appear_in_its_own_turn(self):
        segments, _ = brief.read_transcript(self.path)
        notes = brief.demo_brief()
        notes.notes[0].turn = 3
        with self.assertRaisesRegex(ValueError, "topic must appear"):
            brief.cite(notes, segments)

    def test_invalid_briefs(self):
        segments, _ = brief.read_transcript(self.path)
        notes = brief.demo_brief().notes
        empty = brief.Note(kind="topic", text="  ", turn=1)
        for case in [[], notes[1:], notes * 5, [empty]]:
            with self.subTest(length=len(case)), self.assertRaises(ValueError):
                brief.cite(brief.Brief(notes=case), segments)

    def test_truncated_or_refused_responses(self):
        for i, (status, parsed) in enumerate(
            [("incomplete", brief.demo_brief()), ("completed", None)]
        ):
            self.out = self.root / str(i)
            self.result = self.out / "brief.json"
            self.parse.return_value = SimpleNamespace(
                status=status, output_parsed=parsed
            )
            self.rejected()

    def test_existing_directory_stops_before_api_call(self):
        self.out.mkdir()
        self.rejected()
        self.factory.assert_not_called()

    def test_overlapping_speech_preserves_input_order(self):
        self.turns[1]["start"] = 0
        self.save()
        self.run_live()
        evidence = json.loads(self.result.read_bytes())["notes"][0]["evidence"]
        self.assertEqual(evidence, self.turns[1])

    def test_incomplete_transcript(self):
        for state in ["failed", "running", "partial", None]:
            self.source["status"] = state
            self.save()
            self.rejected()
        self.factory.assert_not_called()

    def test_invalid_turns(self):
        original = self.turns[0]
        for change in [
            {"start": -1},
            {"start": True},
            {"end": 0},
            {"end": 71},
            {"end": float("nan")},
            {"speaker": "S0"},
            {"speaker": "Real Name"},
            {"text": "  "},
            {"text": "x" * 4001},
        ]:
            self.turns[0] = {**original, **change}
            self.save()
            with self.subTest(field=list(change)[0]):
                self.assertNotIn("Real Name", self.rejected())
        self.factory.assert_not_called()

    def test_empty_malformed_or_oversized_transcript(self):
        self.source["segments"] = []
        self.save()
        self.rejected()
        for data in [b"{", b"x" * (brief.MAX_BYTES + 1)]:
            self.path.write_bytes(data)
            self.rejected()
        self.factory.assert_not_called()
