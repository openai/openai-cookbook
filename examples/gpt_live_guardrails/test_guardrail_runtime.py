"""Run offline from this directory with python -m unittest discover."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock

from guardrail_runtime import GuardrailRuntime
from term_detector import build_term_matcher, find_term_matches


PCM = b"\x01\x00" * 480  # 20 ms of mono PCM16 at 24 kHz


def output_guard():
    return GuardrailRuntime(
        24000, input_check=None, input_action=None, input_reintervention_gap_seconds=1,
        terms=["milk"], build_matcher=build_term_matcher, find_matches=find_term_matches,
        transcript_wait_seconds=0.5,
    )


class GuardrailRestartTests(IsolatedAsyncioTestCase):
    async def restart(self, guard):
        # LiveSession stops the workers before closing and reusing the same hooks.
        guard.close()
        await guard.aclose()
        await guard.prepare()

    async def test_verified_playback_restarts_at_zero(self):
        guard = output_guard()
        session = Mock()
        await guard.prepare()
        previous = {"start_ms": 100, "end_ms": 120, "delta": "mi"}
        guard.enqueue_output_delta(previous)
        guard.on_audio(PCM, previous, session)
        await self.restart(guard)

        current = {"start_ms": 0, "end_ms": 20, "delta": "Hello."}
        guard.on_audio(PCM, current, session)
        session.publish_verified_output.assert_not_called()
        guard.enqueue_output_delta(current)
        self.assertEqual(guard.checks.get_nowait(), (guard.generation, current))
        self.assertEqual(await guard.detector.push(current["delta"]), [])
        guard.verified_output.approve(guard.detector)
        guard.verified_output.drain(session)
        session.publish_verified_output.assert_called_once_with("Hello.", PCM)

    async def test_intervention_preserves_timestamps_within_connection(self):
        guard = output_guard()
        session = Mock()
        await guard.prepare()
        guard.on_audio(PCM, {"start_ms": 100, "end_ms": 120}, session)
        guard.stop_output(reason="output")
        guard.resume_output()
        with self.assertRaisesRegex(RuntimeError, "out of order"):
            guard.on_audio(PCM, {"start_ms": 0, "end_ms": 20}, session)

    async def test_restart_during_intervention_allows_new_input(self):
        guard = GuardrailRuntime(
            24000, input_check=lambda answers, runtime: runtime.stop_output(),
            input_action=None, input_reintervention_gap_seconds=1,
        )
        session = Mock()
        await guard.prepare()
        guard.on_event({"type": "session.input_transcript.delta", "event_id": "old"}, session)
        guard.handle_validated_input("old", [], session)
        self.assertIsNotNone(guard.blocked_until)
        await self.restart(guard)

        self.assertIsNone(guard.blocked_until)
        self.assertFalse(guard.acks)
        self.assertTrue(guard.actions.empty())
        guard.on_audio(b"\x01\x00", {}, session)
        session.audio.play.assert_called_once_with(b"\x01\x00")
        guard.handle_validated_input("old", [], session)
        self.assertIsNone(guard.blocked_until)
        guard.on_event({"type": "session.input_transcript.delta", "event_id": "new"}, session)
        guard.handle_validated_input("new", [], session)
        self.assertIsNotNone(guard.blocked_until)
        self.assertEqual(guard.actions.get_nowait(), ("input", guard.blocked_until))
