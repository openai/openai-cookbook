"""Exercise the live adapters without opening a network connection."""
import base64
import io
import json
import os
import sys
import unittest
import wave
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live_audio as live

EXAMPLE = Path(__file__).resolve().parents[1]


class OptionalClientTests(unittest.TestCase):
    def test_live_capture_explains_missing_or_wrong_package(self):
        for module in (None, object()):
            with (
                self.subTest(module=module),
                patch.dict(sys.modules, {"websocket": module}),
                self.assertRaisesRegex(RuntimeError, "websocket-client"),
            ):
                live.render_passage(
                    "Hello", voice="marin", instructions="", model="gpt-live-1"
                )

    def test_missing_client_creates_no_partial_replay(self):
        import tempfile

        import conversation_eval

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(sys.modules, {"websocket": None}),
        ):
            destination = Path(tmp) / "trial"
            with self.assertRaisesRegex(RuntimeError, "websocket-client"):
                conversation_eval.replay_conversation({}, {}, {}, destination)
            self.assertFalse(destination.exists())
            with self.assertRaisesRegex(RuntimeError, "websocket-client"):
                conversation_eval.prepare_callers(
                    {}, destination, model="test", voice="test", evaluator_model="test"
                )
            self.assertFalse(destination.exists())
            with (
                patch.object(conversation_eval, "load_callers", return_value={}),
                self.assertRaisesRegex(RuntimeError, "websocket-client"),
            ):
                conversation_eval.benchmark(
                    [{"version": "one", "voice_id": "test"}],
                    {"cases": [{"split": "development"}]},
                    tmp,
                    destination,
                )
            self.assertFalse(destination.exists())


class ResponsesTests(unittest.TestCase):
    def setUp(self):
        self.audio = (EXAMPLE / "fixtures/audio/lakshmi-before.wav").read_bytes()

    def test_creation_uses_project_key_and_returns_id(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.object(
            live, "_post", return_value={"id": "voice_saved"}
        ) as post:
            self.assertEqual(live.create_voice("An adult voice speaking calmly.", name="Trial"), "voice_saved")
        post.assert_called_once_with("/v1/audio/voices", {
            "name": "Trial", "type": "prompt", "prompt": "An adult voice speaking calmly.", "model": "auto",
        }, "test")

    def test_creation_preserves_the_shared_script_hint(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.object(
            live, "_post", return_value={"id": "voice_saved"}
        ) as post:
            live.create_voice("A warm Spanish voice.", name="Trial", script_hint="Hola, gracias por venir.")
        self.assertEqual(post.call_args.args[1]["script_hint"], "Hola, gracias por venir.")
        self.assertEqual(post.call_args.args[1]["prompt"], "A warm Spanish voice.")

    def test_pair_keeps_blind_order_exact_bytes_and_strict_schema(self):
        after = (EXAMPLE / "fixtures/audio/lakshmi-after.wav").read_bytes()
        schema = {"type": "object", "properties": {"pick": {"type": "string"}},
                  "required": ["pick"], "additionalProperties": False}
        response = {"status": "completed", "output": [{"type": "reasoning"}, {"type": "message",
                    "content": [{"type": "output_text", "text": '{"pick":"B"}'}]}]}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "generation", "OPENAI_PERCEPTIONS_API_KEY": "evaluator"}), patch.object(
            live, "_post", return_value=response
        ) as post:
            self.assertEqual(live.assess([("A", after), ("B", self.audio)], instructions="Compare.",
                                         task="Check the target vowel.", model="my-eval", schema=schema), {"pick": "B"})
        endpoint, body, key = post.call_args.args
        self.assertEqual((endpoint, key, body["model"], body["store"]), ("/v1/responses", "evaluator", "my-eval", False))
        self.assertEqual(body["text"]["format"]["schema"], schema)
        self.assertTrue(body["text"]["format"]["strict"])
        task, a, wav_a, b, wav_b = body["input"][0]["content"]
        self.assertEqual([task["text"], a["text"], b["text"]], ["Check the target vowel.", "A", "B"])
        for part, original in ((wav_a, after), (wav_b, self.audio)):
            self.assertEqual(part["type"], "input_audio")
            self.assertEqual(base64.b64decode(part["audio_url"].split(",", 1)[1]), original)

    def test_plain_assessment_uses_project_key_and_reads_message_text(self):
        response = {"status": "completed", "output": [
            {"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": "First vowel is short."}]}
        ]}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "project"}, clear=True), patch.object(
            live, "_post", return_value=response
        ) as post:
            result = live.assess([("A", self.audio)], instructions="Listen", task="Describe", model="eval")
        self.assertEqual(result, "First vowel is short.")
        self.assertNotIn("text", post.call_args.args[1])
        self.assertEqual(post.call_args.args[2], "project")

    def test_audio_grading_timeout_reaches_the_http_transport(self):
        response_body = {"status": "completed", "output": [{"type": "message",
                         "content": [{"type": "output_text", "text": "Assessment."}]}]}
        for options, seconds in (({}, 600), ({"request_timeout": 240}, 240)):
            with (
                self.subTest(seconds=seconds),
                patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
                patch.object(live, "build_opener") as opener,
            ):
                response = io.BytesIO(json.dumps(response_body).encode())
                opener.return_value.open.return_value = response
                result = live.assess([("A", self.audio)], instructions="Listen", task="Assess", model="eval", **options)
                self.assertEqual(result, "Assessment.")
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
                self.assertEqual(request.get_method(), "POST")
                self.assertEqual(request.get_header("Authorization"), "Bearer test")
                self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], seconds)

    def test_post_honors_https_proxy_and_bypass(self):
        for bypass in ("", "api.openai.com"):
            with (
                self.subTest(bypass=bypass),
                patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.example:3128", "NO_PROXY": bypass}, clear=True),
                patch("http.client.HTTPSConnection.set_tunnel") as tunnel,
                patch("http.client.HTTPSConnection.request", side_effect=OSError("stop before sending")),
            ):
                with self.assertRaisesRegex(OSError, "stop before sending"):
                    live._post("/v1/responses", {"model": "eval"}, "test")
                if bypass:
                    tunnel.assert_not_called()
                else:
                    self.assertEqual(tunnel.call_args.args[0], "api.openai.com")

    def test_post_rejects_redirect_without_forwarding_credentials(self):
        response = MagicMock(status=302, code=302, reason="Found")
        response.info.return_value = {"location": "https://other.example/", "x-request-id": "req_test"}
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("http.client.HTTPSConnection.request") as request,
            patch("http.client.HTTPSConnection.getresponse", return_value=response),
            self.assertRaisesRegex(RuntimeError, "HTTP 302 .*req_test"),
        ):
            live._post("/v1/responses", {}, "test")
        request.assert_called_once()

    def test_invalid_grading_timeout_is_rejected_before_network_access(self):
        for value in (0, -1, float("inf"), "600"):
            with self.subTest(value=value), patch.object(live, "_post") as post, self.assertRaises(ValueError):
                live.assess([("A", self.audio)], instructions="Listen", task="Assess", model="eval", request_timeout=value)
            post.assert_not_called()

    def test_incomplete_or_refused_response_is_not_a_grade(self):
        responses = [{"status": "incomplete"}, {"status": "completed", "output": [{"type": "message",
                      "content": [{"type": "refusal", "refusal": "declined"}]}]}]
        for response in responses:
            with self.subTest(response=response), patch.dict(os.environ, {"OPENAI_API_KEY": "test"}, clear=True), patch.object(
                live, "_post", return_value=response
            ), self.assertRaises(RuntimeError):
                live.assess([("A", self.audio)], instructions="Listen", task="Compare", model="eval")

    def test_invalid_wav_is_rejected_locally(self):
        with patch.object(live, "_post") as send, self.assertRaises((EOFError, wave.Error, ValueError)):
            live.assess([("A", self.audio[:-70])], instructions="Listen", task="Transcribe", model="eval")
        send.assert_not_called()

    def test_design_reading_requires_all_words_and_withholds_the_passage(self):
        passage = "¿Revisamos el color? La textura es suave."
        with patch.object(live, "assess", side_effect=[
            "Revisamos el color, la textura es suave.", "Revisamos el color.",
        ]) as transcribe:
            live.transcribe_reading(self.audio, model="eval", passage=passage)
            with self.assertRaisesRegex(ValueError, "complete reading"):
                live.transcribe_reading(self.audio, model="eval", passage=passage)
        self.assertNotIn(passage, str(transcribe.call_args.kwargs))


class LiveSocket:
    """Drive wall time with the audio delivered, then confirm the explicit close."""
    def __init__(self, events):
        self.events = iter(events)
        self.sent = []
        self.now = 0.
        self.timeout = 0.
        self.closed = False

    def settimeout(self, seconds):
        self.timeout = seconds

    def send(self, raw):
        self.sent.append(json.loads(raw))

    def recv(self):
        event = next(self.events, None)
        if event is None:
            if self.sent[-1]["type"] == "session.close":
                return json.dumps({"type": "session.closed", "reason": "close_requested"})
            self.now += self.timeout
            raise TimeoutError
        if event["type"] == "session.output_audio.delta":
            self.now += len(base64.b64decode(event["delta"])) / 48_000
        return json.dumps(event)

    def close(self):
        self.closed = True


def output(chunk):
    return {"type": "session.output_audio.delta", "delta": base64.b64encode(chunk).decode()}


class LiveCaptureTests(unittest.TestCase):
    def setUp(self):
        self.session = {"model": "gpt-live-1", "instructions": "Read once.", "audio": {
            "format": {"type": "audio/pcm", "rate": 24000}, "output": {"voice": {"id": "voice_saved"}}}}
        self.events = [{"type": "session.started", "session": deepcopy(self.session)},
                       {"type": "session.instructions.appended", "client_event_id": "read-sentence"}]
        self.speech = b"\x00\x10" * 2400
        self.silence = bytes(4800)

    def test_render_waits_through_a_pause_and_confirms_close(self):
        self.events += [output(self.speech), {"type": "session.output_transcript.delta", "delta": "First"}]
        self.events += [output(self.silence)] * 18
        self.events += [output(self.speech), {"type": "session.output_transcript.delta", "delta": " second"}]
        self.events += [output(self.silence)] * 40
        sock = LiveSocket(self.events)
        module = MagicMock()
        module.WebSocketTimeoutException = TimeoutError
        module.create_connection.return_value = sock
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch.dict(sys.modules, {"websocket": module}), patch.object(
            live.time, "monotonic", side_effect=lambda sock=sock: sock.now
        ):
            raw = live.render_passage("First second", voice="voice_saved", instructions="Read once.", model="gpt-live-1")
        self.assertTrue(sock.closed)
        start, command = sock.sent[:2]
        self.assertEqual(start["session"]["audio"]["output"]["voice"], {"id": "voice_saved"})
        self.assertEqual(command["content"], "Read aloud: First second")
        self.assertEqual(sock.sent[-1]["type"], "session.close")
        self.assertTrue(any(evt["type"] == "session.input_audio.append" for evt in sock.sent))
        with wave.open(io.BytesIO(raw)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()), (24000, 1, 2))
            self.assertEqual(wav.readframes(wav.getnframes()), self.speech + 18 * self.silence + self.speech + 3 * self.silence)

    def test_long_reading_requires_the_explicit_longer_capture_limit(self):
        events = self.events + [output(self.speech)] * 900
        events += [{"type": "session.output_transcript.delta", "delta": "A complete long reading."}]
        events += [output(self.silence)] * 40
        for limit in (75, 300):
            sock = LiveSocket(events)
            with self.subTest(limit=limit), patch.object(live.time, "monotonic", side_effect=lambda sock=sock: sock.now):
                if limit == 75:
                    with self.assertRaises(TimeoutError):
                        live._record(sock, TimeoutError, self.session, "Long reading", max_seconds=limit)
                else:
                    raw = live._record(sock, TimeoutError, self.session, "Long reading", max_seconds=limit)
                    with wave.open(io.BytesIO(raw)) as recording:
                        self.assertGreater(recording.getnframes() / recording.getframerate(), 90)
                    self.assertEqual(sock.sent[-1]["type"], "session.close")

    def test_invalid_capture_limits_are_rejected_before_connecting(self):
        for value in (0, -1, float("inf"), float("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                live.render_passage("Hola", voice="stock", instructions="Read once.", model="live", max_seconds=value)

    def test_partial_capture_cannot_complete_on_early_server_close(self):
        self.events += [output(self.speech), {"type": "session.closed", "reason": "close_requested"}]
        sock = LiveSocket(self.events)
        with patch.object(live.time, "monotonic", side_effect=lambda sock=sock: sock.now), self.assertRaisesRegex(RuntimeError, "before"):
            live._record(sock, TimeoutError, self.session, "First second")

    def test_missing_acknowledgment_or_speech_times_out(self):
        for events in (self.events[:1] + [output(self.speech)], self.events + [output(self.silence)]):
            sock = LiveSocket(events)
            with self.subTest(events=len(events)), patch.object(live.time, "monotonic", side_effect=lambda sock=sock: sock.now), self.assertRaises(TimeoutError):
                live._record(sock, TimeoutError, self.session, "First second")
            self.assertNotIn("session.close", [ev["type"] for ev in sock.sent])

    @unittest.skipUnless(os.environ.get("HINDI_RUN_ARCHIVE"), "Set HINDI_RUN_ARCHIVE to replay original socket events")
    def test_original_socket_trace_and_untrimmed_pcm(self):
        archive = Path(os.environ["HINDI_RUN_ARCHIVE"])
        base = archive / "runs/perceptions-direct-v1/personal/person-lakshmi/before"
        selected = json.loads((base / "live-evidence.json").read_text(encoding="utf-8"))
        path = next(p for p in (base / "captures").glob("*/evidence.json")
                    if json.loads(p.read_text(encoding="utf-8")) == selected)
        with wave.open(str(path.parent / "untrimmed.wav")) as wav:
            pcm = wav.readframes(wav.getnframes())
        offset = 0
        events = []
        for event in selected["events"]:
            if event["type"] == "session.output_audio.delta":
                end = offset + event["audioBytes"]
                event = output(pcm[offset:end])
                offset = end
            events.append(event)
        self.assertEqual(offset, len(pcm))
        sock = LiveSocket(events)
        with patch.object(live.time, "monotonic", side_effect=lambda sock=sock: sock.now):
            passage = selected["request"]["command"]["content"].removeprefix("Read aloud: ")
            result = live._record(sock, TimeoutError, selected["request"]["session"], passage)
        self.assertEqual(result, (path.parent / "audio.wav").read_bytes())
        self.assertEqual(sock.sent[-1]["type"], "session.close")
