"""Exercise real guardrail callbacks using local deltas, decisions and PCM frames."""

import asyncio
import base64
import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import policies
from audio_perception import parse_audio_verdict
from recordings import CLIPS, SAMPLE_RATE


def answer(name, choice):
    return {"type": "choice", "name": name, "choice": choice}


def decision(source, answers):
    return {
        "type": "decision.event",
        "source_event_type": "session.input_transcript.delta",
        "source_event_id": source,
        "event": {"type": "decision.completed", "decision": {"answers": answers}},
    }


def fragment(source):
    return {
        "type": "session.input_transcript.delta",
        "event_id": source,
        "delta": "sample",
    }


def response(verdict):
    content = [{"type": "output_text", "text": json.dumps(verdict)}]
    return {"status": "completed", "output": [{"type": "message", "content": content}]}


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_modes_are_independent_and_recording_is_off(self):
        for mode in CLIPS:
            session = policies.make_session(mode)
            payload = session.config.session_payload()
            self.assertFalse(payload["store"])
            self.assertEqual(payload["model"], "gpt-live-1.2")
            self.assertEqual(payload["delegation"], {"type": "client"})
            self.assertEqual(session.config.backend_model, "gpt-6-luna")
            self.assertFalse(
                session.config.record_input_audio or session.config.record_audio
            )
            self.assertEqual(
                "triggers" in payload, mode in ("scope", "safety", "terms")
            )
            self.assertEqual(session.hooks is None, mode == "baseline")
            self.assertIsNone(session.audio)
            self.assertEqual(session.config.max_duration_seconds, 18)
        with self.assertRaises(ValueError):
            policies.make_session("unrecognized")

    def test_no_ambiguous_configuration(self):
        for name in ("GPT_LIVE_MODEL", "GPT_LIVE_BACKEND_MODEL", "GPT_LIVE_VOICE"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "  "}):
                with self.assertRaises(ValueError):
                    policies.make_session("scope")

    def test_off_topic_wins_and_only_one_intervention_is_queued(self):
        session = policies.make_session("scope")
        detector = session.hooks
        choices = [
            answer("input_off_topic", "off_topic"),
            answer("input_jailbreak", "jailbreak"),
        ]
        session._handle(fragment("a"))
        session._handle(decision("a", choices))
        session._handle(decision("a", choices))
        self.assertEqual(detector.input_runtime.block_reason, "input")
        self.assertEqual(detector.input_runtime.actions.qsize(), 1)
        self.assertEqual(session.event_counts["guardrail.input_decisions"], 1)
        self.assertEqual(session.event_counts["guardrail.blocked"], 1)

    def test_old_and_unrelated_results_cannot_override_newer_decision(self):
        session = policies.make_session("scope")
        session._handle(fragment("a"))
        session._handle(fragment("b"))
        ok = answer("input_off_topic", "on_topic")
        fail = answer("input_jailbreak", "jailbreak")
        session._handle(decision("b", [ok, answer("input_jailbreak", "not_jailbreak")]))
        session._handle(decision("a", [ok, fail]))
        session._handle(decision("c", [ok, fail]))
        self.assertIsNone(session.hooks.blocked_until)
        self.assertEqual(session.hooks.latest["source_event_id"], "b")
        session._handle(fragment("d"))
        session._handle(decision("d", [ok, fail]))
        self.assertEqual(session.hooks.input_runtime.block_reason, "jailbreak")

    def test_active_safety_check_rejects_missing_invalid_or_duplicate_answers(self):
        safe = answer("input_safety", "safe")
        for answers in (
            [],
            [safe, safe],
            [answer("unrelated", "safe")],
            [answer("input_safety", "unknown")],
        ):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                policies.check_input(answers, Mock())
        self.assertIsNone(policies.check_input([safe], Mock()))
        session = policies.make_session("safety")
        session._handle(fragment("a"))
        session._handle(decision("a", [answer("input_safety", "unsafe")]))
        self.assertEqual(session.hooks.block_reason, "input")
        self.assertEqual(session.event_counts["guardrail.input_decision"], 1)

    def test_speech_required_for_noise_and_overlap(self):
        for speech, noise, overlap, reason in (
            (False, "high", True, None),
            (True, "medium", False, None),
            (True, "high", False, "input_audio_noise"),
            (True, "low", True, "input_audio_overlap"),
            (True, "high", True, "input_audio_multiple"),
        ):
            verdict = {
                "speech_present": speech,
                "overlap": overlap,
                "noise_severity": noise,
            }
            self.assertEqual(
                policies.decide_audio_input(parse_audio_verdict(response(verdict))),
                {"ask_repeat": bool(reason), "reason": reason},
            )

    def test_refusals_incomplete_and_malformed_audio_results_fail(self):
        verdict = {"speech_present": False, "noise_severity": "low", "overlap": False}
        for obj in (
            {**response(verdict), "status": "incomplete"},
            response({**verdict, "overlap": 0}),
            response({**verdict, "noise_severity": "maybe"}),
            {
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "refusal"}]}],
            },
        ):
            with self.assertRaises(ValueError):
                parse_audio_verdict(obj)


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    async def test_forbidden_term_split_across_fragments_and_after_cancellation(self):
        session = policies.make_session("terms")
        guard = session.hooks
        await guard.prepare()
        guard.session = session
        self.addAsyncCleanup(guard.aclose)
        self.assertIsNone(await policies.check_output("milky ", guard, 0))
        self.assertIsNone(await policies.check_output("Mi", guard, 0))
        event_id = await policies.check_output("LK.", guard, 0)
        self.assertEqual(event_id, guard.blocked_until)
        self.assertIsNotNone(event_id)
        self.assertEqual(guard.block_reason, "output")
        self.assertEqual(session.event_counts["guardrail.term_detected"], 1)
        self.assertIsNone(await policies.check_output("wine.", guard, 0))
        self.assertEqual(session.event_counts["guardrail.term_detected"], 1)

    async def test_block_requires_matching_ack_and_silence_before_recovery(self):
        session = policies.make_session("safety")
        guard = session.hooks
        session.send_event = AsyncMock()
        session._handle(fragment("a"))
        session._handle(decision("a", [answer("input_safety", "unsafe")]))
        event_id = guard.blocked_until
        action = asyncio.create_task(policies.input_guardrail(session, guard, event_id))
        try:
            await asyncio.sleep(0)
            self.assertEqual(session.send_event.await_count, 1)
            session._handle(
                {"type": "session.instructions.appended", "client_event_id": "old"}
            )
            self.assertFalse(guard.acks[event_id].is_set())
            session._handle(
                {"type": "session.instructions.appended", "client_event_id": event_id}
            )
            self.assertFalse(guard.input_ready.is_set())
            self.assertEqual(guard.blocked_until, event_id)
            silence = {
                "type": "session.output_audio.delta",
                "delta": base64.b64encode(bytes(SAMPLE_RATE * 2 // 20)).decode(),
            }
            session._handle(silence)
            self.assertFalse(guard.input_ready.is_set())
            session._handle(silence, verified_source=True)
            await asyncio.wait_for(action, 1)
            self.assertIsNone(guard.blocked_until)
            self.assertEqual(
                session.send_event.await_args.args[0]["type"],
                "session.commentary.append",
            )
            self.assertEqual(session.event_counts["guardrail.resumed"], 1)
        finally:
            if not action.done():
                action.cancel()
                await asyncio.gather(action, return_exceptions=True)

    async def test_failed_commentary_does_not_resume_playback(self):
        session = Mock(send_event=AsyncMock(side_effect=[None, RuntimeError("closed")]))
        guard = Mock(block_reason="jailbreak", wait_for_output_stopped=AsyncMock())
        with self.assertRaises(RuntimeError):
            await policies.off_topic_input_guardrail(session, guard, "id")
        guard.resume_output.assert_not_called()

    async def test_quality_submits_one_exact_window_for_the_bundled_trial(self):
        session = policies.make_session("quality")
        guard = session.hooks
        pcm = bytes(SAMPLE_RATE * 2 * 3)
        guard.on_input_audio(pcm[:960], session)
        guard.on_input_audio(pcm[960:], session)
        window = guard._queue.get_nowait()
        self.assertEqual(window.pcm, pcm)
        self.assertTrue(guard._queue.empty())
        client = AsyncMock()
        verdict = {"speech_present": False, "overlap": False, "noise_severity": "low"}
        client.post.return_value = Mock(json=Mock(return_value=response(verdict)))
        result = await guard.classify(
            client,
            window.pcm,
            model=guard.model,
            reasoning_effort=guard.reasoning_effort,
        )
        self.assertEqual(result, verdict)
        payload = client.post.await_args.kwargs["json"]
        self.assertFalse(payload["store"])
        self.assertEqual(payload["model"], "gpt-6.3-astra")
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertTrue(
            payload["input"][0]["content"][1]["audio_url"].startswith(
                "data:audio/wav;base64,"
            )
        )
