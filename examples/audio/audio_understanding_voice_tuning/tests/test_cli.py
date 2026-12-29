"""Offline checks for the shipped command and the bounds on the opt-in trial."""

import hashlib
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import voice_tuning as app

ARTICLE = app.HERE / "guides" / "voice-tuning" / "README.md"


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "run"
        self.args = ["--live", "--output", str(self.path)]
        # Windows may need SystemRoot to start the child interpreter.
        self.offline_env = {
            name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ
        }
        self.enterContext(
            patch.dict(
                os.environ, {**self.offline_env, "OPENAI_API_KEY": "test"}, clear=True
            )
        )
        self.client = self.enterContext(patch.object(app, "live_websocket_client"))
        self.render = self.enterContext(patch.object(app, "render_passage"))
        self.transcribe = self.enterContext(patch.object(app, "transcribe_reading"))
        self.grade = self.enterContext(patch.object(app, "assess"))
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.err = self.enterContext(redirect_stderr(StringIO()))
        fixture = app.read_fixture("hindi_lakshmi_recorded.json")
        self.before = fixture["before_feedback"]
        self.after = fixture["after_feedback"]
        for feedback in self.before, self.after:
            feedback["pronunciation"]["audibleOccurrences"] = "one"
            feedback["pronunciation"]["occurrences"].pop()
        self.pair = fixture["comparison"]["feedback"]
        self.pair["pronunciation"]["occurrences"].pop()
        self.audio = [
            (app.FIXTURES / fixture["recordings"][name]).read_bytes()
            for name in ("before", "after")
        ]
        self.render.side_effect = self.audio
        self.transcribe.return_value = "कल मेरी मुलाकात लक्ष्मी से हुई।"

    def test_saved_replay_runs_from_another_directory_without_packages_or_keys(self):
        result = subprocess.run(
            [sys.executable, "-I", "-S", app.__file__],
            cwd=self.path.parent,
            env=self.offline_env,
            check=True,
            capture_output=True,
            text=True,
        )
        for value in (
            "Hindi | improved | 2",
            "Spanish | 3",
            "1.3 | 2.0 | 5.0",
            "Arabic | 2",
        ):
            self.assertIn(value, result.stdout)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_default_replay_never_connects_even_with_key(self):
        app.main([])
        self.assertIn("Saved model judgments", self.out.getvalue())
        self.client.assert_not_called()
        self.render.assert_not_called()
        self.grade.assert_not_called()

    def test_article_table_matches_all_saved_spanish_scores(self):
        app.replay()
        output = self.out.getvalue().splitlines()
        article = ARTICLE.read_text(encoding="utf-8")
        rows = [line for line in article.splitlines() if line.startswith("| ")]
        scores = [
            line for line in output if line.startswith("  ") and line.count(" | ") == 3
        ]
        self.assertEqual(len(scores), 6)
        self.assertEqual(len(rows), 7)
        for actual, row in zip(scores[1:], rows[2:], strict=True):
            self.assertEqual(
                actual.strip().split(" | ")[1:], row.strip("| ").split(" | ")[1:]
            )

    def test_replay_rejects_missing_or_replaced_reader_clips(self):
        article = ARTICLE.read_text(encoding="utf-8")
        manifest = app.read_fixture("arabic_assistant_pair.json")
        original_open = Path.open
        for clip in manifest["clips"]:
            excerpt = app.FIXTURES / clip["listening_excerpt"]["file"]
            self.assertIn(excerpt.name, article)

            def substitute(path, *args, target=excerpt, **kwargs):
                if path == target:
                    path = self.path
                return original_open(path, *args, **kwargs)

            with (
                patch.object(Path, "open", substitute),
                self.subTest(file=excerpt.name),
            ):
                with self.assertRaises(FileNotFoundError):
                    app.replay()
                self.path.write_bytes(self.audio[0])
                with self.assertRaisesRegex(ValueError, "WAV hash"):
                    app.replay()
                self.path.unlink()
        self.assertNotIn("verified excerpts", self.out.getvalue())

    def test_no_implicit_spend_or_overwrite(self):
        for args in (["--live"], self.args[1:], ["--liv", *self.args[1:]]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as caught:
                app.main(args)
            self.assertEqual(caught.exception.code, 2)
        self.client.assert_not_called()
        self.path.mkdir()
        result = self.path / "report.json"
        result.write_bytes(b"original")
        with self.assertRaises(SystemExit):
            app.main(self.args)
        self.assertEqual(result.read_bytes(), b"original")
        self.render.assert_not_called()

    def test_missing_credentials_model_and_client_fail_before_writing(self):
        for var in ("OPENAI_API_KEY", "OPENAI_LIVE_MODEL", "OPENAI_AUDIO_EVAL_MODEL"):
            with patch.dict(os.environ, {var: " "}), self.assertRaises(SystemExit):
                app.main(self.args)
        self.assertIn("OPENAI_API_KEY", self.err.getvalue())
        self.client.side_effect = RuntimeError("internal")
        with self.assertRaises(SystemExit):
            app.main(self.args)
        self.assertIn("websocket-client", self.err.getvalue())
        self.assertFalse(self.path.exists())
        self.render.assert_not_called()

    def test_live_output_creates_missing_parent(self):
        self.grade.return_value = self.after
        output = self.path.parent / "local-runs" / "hindi-01"
        app.main(["--live", "--output", str(output)])
        self.assertTrue((output / "report.json").is_file())

    def test_no_cue_stops_after_one_take(self):
        self.grade.return_value = self.after
        app.main(self.args)
        self.render.assert_called_once()
        self.assertEqual(self.render.call_args.kwargs["model"], "gpt-live-1.2")
        self.grade.assert_called_once()
        self.assertEqual(self.grade.call_args.kwargs["model"], "gpt-6.3-astra")
        self.assertEqual(
            {p.name for p in self.path.iterdir()}, {"before.wav", "report.json"}
        )
        report = json.loads((self.path / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["outcome"], "no_retry")
        self.assertIsNone(report["cue"])
        self.assertNotIn("after", report)

    def test_one_cue_retries_once_and_preserves_blind_assignment(self):
        self.grade.side_effect = [self.before, self.after, self.pair]
        with patch.object(
            app.secrets.SystemRandom, "shuffle", lambda _, order: order.reverse()
        ):
            app.main(self.args)
        self.assertEqual(self.render.call_count, 2)
        self.assertEqual(self.transcribe.call_count, 2)
        self.assertEqual(self.grade.call_count, 3)
        report = json.loads((self.path / "report.json").read_text(encoding="utf-8"))
        first, second = self.render.call_args_list
        self.assertEqual(first.args, second.args)
        self.assertEqual(
            second.kwargs["instructions"],
            first.kwargs["instructions"] + "\n" + report["cue"],
        )
        self.assertEqual(report["assignment"], {"A": "after", "B": "before"})
        self.assertEqual(report["outcome"], "improved")
        self.assertEqual(
            self.grade.call_args.args[0],
            [("Clip A", self.audio[1]), ("Clip B", self.audio[0])],
        )
        for name in ("before", "after"):
            wav = (self.path / f"{name}.wav").read_bytes()
            self.assertEqual(
                hashlib.sha256(wav).hexdigest(), report[name]["audio"]["sha256"]
            )

    def test_failed_retry_keeps_first_recording_without_a_final_verdict(self):
        self.grade.return_value = self.before
        self.render.side_effect = [
            self.audio[0],
            RuntimeError("sensitive handshake data"),
        ]
        with self.assertRaises(SystemExit) as caught:
            app.main(self.args)
        self.assertEqual(caught.exception.code, 1)
        self.assertNotIn("sensitive", self.err.getvalue())
        self.assertEqual(list(self.path.iterdir()), [self.path / "before.wav"])

    def test_invalid_transcript_or_feedback_cannot_trigger_retry(self):
        self.transcribe.side_effect = ValueError("incomplete reading")
        with self.assertRaises(SystemExit):
            app.main(self.args)
        self.grade.assert_not_called()
        self.transcribe.side_effect = None
        self.grade.return_value = {**self.before, "targetName": "Wrong target"}
        with self.assertRaises(SystemExit):
            app.main(["--live", "--output", str(self.path.parent / "invalid")])
        self.assertEqual(self.render.call_count, 2)
        self.assertFalse(list(self.path.parent.rglob("report.json")))


if __name__ == "__main__":
    unittest.main()
