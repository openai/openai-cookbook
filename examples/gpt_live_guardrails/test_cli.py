"""Exercise command boundaries without credentials, devices or a network."""

import asyncio
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import guardrails
from policies import make_session


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ,
                {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ},
                clear=True,
            )
        )
        self.stdout = self.enterContext(redirect_stdout(StringIO()))
        self.stderr = self.enterContext(redirect_stderr(StringIO()))

    def test_offline_from_another_directory_without_key_or_packages(self):
        with TemporaryDirectory() as cwd:
            result = subprocess.run(
                [sys.executable, "-I", "-S", guardrails.__file__],
                cwd=cwd,
                capture_output=True,
                check=True,
            )
            self.assertEqual(list(Path(cwd).iterdir()), [])
        # The child can use a different pipe encoding on Windows.
        for label in (
            b"Scripted demos",
            b"Unsafe detected",
            b"Off-topic detected",
            b"Overlap detected",
        ):
            self.assertIn(label, result.stdout)

    def test_default_does_not_decode_or_connect_with_key_set(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}),
            patch("guardrails.caller_pcm") as decode,
            patch("guardrails.run_live") as run,
        ):
            guardrails.main([])
            run.assert_not_called()
            decode.assert_not_called()

    def test_invalid_options_and_missing_key_never_open_a_device_or_session(self):
        with patch("guardrails.run_live") as run:
            for args in (
                ["--microphone"],
                ["--live", "scope"],
                ["--liv", "terms"],
                ["--devices", "--live", "scope"],
                ["--input-device", "0"],
                ["--output-device", "-2", "--live", "scope", "--microphone"],
            ):
                with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                    guardrails.main(args)
                self.assertEqual(exc.exception.code, 2)
            run.assert_not_called()

    def test_session_errors_never_echo_transport_payloads(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "dummy-key"}),
            patch(
                "guardrails.run_live",
                side_effect=RuntimeError("dummy-key caller-details"),
            ),
        ):
            with self.assertRaises(SystemExit) as exc:
                guardrails.main(["--live", "quality"])
            self.assertEqual(exc.exception.code, 1)
        self.assertNotIn("dummy-key", self.stderr.getvalue())
        self.assertNotIn("caller-details", self.stderr.getvalue())

    def test_summary_distinguishes_silence_and_unfinished_interventions(self):
        session = make_session("scope")
        session.input_transcript = "private input"
        session.output_transcript = "private response"
        session.state = "stopped"
        session.close_confirmed = True
        session.record_event({"type": "guardrail.input_decisions"})
        session._record_output_audio(bytes(960))
        with self.assertRaisesRegex(guardrails.TrialError, "audible"):
            guardrails.report(session, "scope")
        session._record_output_audio(b"\x40\x06" * 480)
        session.record_event({"type": "guardrail.blocked", "reason": "input"})
        self.assertFalse(session.audible_output)
        with self.assertRaisesRegex(guardrails.TrialError, "intervention"):
            guardrails.report(session, "scope")
        session.record_event({"type": "guardrail.resumed"})
        session._record_output_audio(b"\x40\x06" * 480)
        for _ in range(2001):
            session.record_event({"type": "other"})
        guardrails.report(session, "scope")
        self.assertIn("Interventions: 1", self.stdout.getvalue())
        self.assertIn("Out of scope: 1", self.stdout.getvalue())
        self.assertNotIn("private", self.stdout.getvalue())
        self.assertFalse(session._output_pcm)

    def test_incomplete_checks_and_missing_ack_do_not_report_success(self):
        for mode in ("scope", "safety", "terms", "quality"):
            session = make_session(mode)
            session.input_transcript = session.output_transcript = "words"
            session.audible_output = True
            session.state = "stopped"
            with self.assertRaisesRegex(guardrails.TrialError, "confirmation"):
                guardrails.report(session, mode)
            session.close_confirmed = True
            with self.assertRaises(guardrails.TrialError):
                guardrails.report(session, mode)


class TrialTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(redirect_stdout(StringIO()))
        self.args = SimpleNamespace(
            live="scope", microphone=False, input_device=None, output_device=None
        )
        self.session = Mock(
            start=AsyncMock(), send_pcm=AsyncMock(), wait=AsyncMock(), stop=AsyncMock()
        )
        self.factory = self.enterContext(
            patch("policies.make_session", return_value=self.session)
        )
        self.report = self.enterContext(patch("guardrails.report"))
        self.frame = bytes(960)
        self.decode = self.enterContext(
            patch("guardrails.caller_pcm", return_value=self.frame * 2)
        )

    async def test_paced_file_path_sends_only_caller_bytes(self):
        await guardrails.run_live(self.args)
        self.factory.assert_called_once_with("scope", audio=None)
        self.session.start.assert_awaited_once()
        self.assertEqual(self.session.send_pcm.await_count, 2)
        self.session.send_pcm.assert_awaited_with(self.frame)
        self.session.wait.assert_awaited_once()
        self.session.stop.assert_awaited_once()
        self.report.assert_called_once_with(self.session, "scope")

    async def test_microphone_mode_does_not_mix_in_bundled_audio(self):
        self.args.microphone = True
        self.args.live = "terms"
        self.args.input_device = 3
        self.args.output_device = 5
        device = Mock()
        with patch.dict(sys.modules, {"audio_io": SimpleNamespace(LocalAudio=device)}):
            await guardrails.run_live(self.args)
        self.assertEqual(device.call_args.kwargs["input_device"], 3)
        self.assertEqual(device.call_args.kwargs["output_device"], 5)
        self.assertAlmostEqual(device.call_args.kwargs["playback_buffer_seconds"], 1.11)
        self.decode.assert_not_called()
        self.session.send_pcm.assert_not_awaited()
        self.session.stop.assert_awaited_once()

    async def test_cancelled_or_failed_stream_still_closes(self):
        for step in (self.session.start, self.session.send_pcm, self.session.wait):
            with self.subTest(step=step):
                step.side_effect = asyncio.CancelledError
                with self.assertRaises(asyncio.CancelledError):
                    await guardrails.run_live(self.args)
                self.session.stop.assert_awaited_once()
                self.report.assert_not_called()
                step.side_effect = None
                self.session.stop.reset_mock()

    async def test_decode_failure_prevents_charges(self):
        self.decode.side_effect = ValueError("damaged recording")
        with self.assertRaises(ValueError):
            await guardrails.run_live(self.args)
        self.factory.assert_not_called()
        self.session.start.assert_not_awaited()
