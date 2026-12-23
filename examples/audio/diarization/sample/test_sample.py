"""Offline integration checks with synthetic audio and scripted API responses."""

import base64
import copy
import io
import json
import math
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
import wave

from audio_tools import AudioTools
from common import duration, next_anchors, validate_segments
from diarize import run_recording


def tone(seconds=3):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(
            b"".join(
                struct.pack("<h", int(2000 * math.sin(i * 2 * math.pi * 220 / 16000)))
                for i in range(round(seconds * 16000))
            )
        )
    return output.getvalue()


class Item(SimpleNamespace):
    def model_dump(self, **kwargs):
        return {
            k: [x.model_dump() for x in v] if isinstance(v, list) else v
            for k, v in vars(self).items()
        }


def response(rows=None, call=None, status="completed"):
    text = json.dumps({"segments": rows}) if rows is not None else ""
    output = [
        Item(
            type="reasoning", id="reasoning-test", encrypted_content="opaque-test-value"
        )
    ]
    if call:
        output.append(
            Item(
                type="function_call",
                id="function-test",
                call_id="call-test",
                name="replay_audio",
                arguments=json.dumps(call),
            )
        )
    else:
        output.append(
            Item(
                type="message",
                role="assistant",
                content=[Item(type="output_text", text=text)],
            )
        )
    data = {
        "id": "response-test",
        "status": status,
        "model": "scripted-test-model",
        "output": [x.model_dump() for x in output],
        "usage": None,
    }
    return SimpleNamespace(
        **{**data, "output": output}, output_text=text, model_dump=lambda **kwargs: data
    )


class FakeAPI:
    def __init__(self, replies):
        self.replies, self.requests, self.responses = list(replies), [], self

    def with_options(self, **kwargs):
        return self

    def create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        return self.replies.pop(0)


ROWS = [{"speaker": "S1", "start": 0.1, "end": 1.5, "text": "Synthetic test words."}]
REPLAY = {"source": "target", "start": 0.1, "end": 1.5, "gain_db": 0, "speed": 1}


def options(**changes):
    return SimpleNamespace(
        **dict(
            {
                "model": "scripted-test-model",
                "tools": ["replay"],
                "window_seconds": 240,
                "max_calls": 3,
                "max_tool_calls": 3,
                "max_replay_seconds": 30,
                "max_seconds": 60,
                "max_output_tokens": 2048,
                "reasoning_effort": "medium",
            },
            **changes,
        )
    )


class HarnessTests(unittest.TestCase):
    def test_real_replay_bytes_reach_next_request(self):
        final = [{**ROWS[0], "speaker": "S2"}]
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(final)])
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "run"
            result = run_recording(api, tone(), out, options())
            self.assertEqual(result["status"], "complete")
            self.assertEqual(
                json.loads((out / "window-000/draft.json").read_text())["segments"],
                ROWS,
            )
            history = api.requests[2]["input"]
            tool_result = next(
                item for item in history if item.get("type") == "function_call_output"
            )
            self.assertEqual(tool_result["call_id"], "call-test")
            actual = history[-1]["content"][-1]["audio_url"]
            audio = base64.b64decode(actual.partition(",")[2])
            self.assertEqual(audio, (out / "window-000/replays/001.wav").read_bytes())
            self.assertAlmostEqual(duration(audio), 1.4, places=2)
            self.assertTrue(any(item.get("encrypted_content") for item in history))
            self.assertEqual(api.requests[1]["tool_choice"]["name"], "replay_audio")
            self.assertEqual(api.requests[2]["tool_choice"], "none")

    def test_incomplete_final_keeps_draft_as_partial(self):
        api = FakeAPI(
            [response(ROWS), response(call=REPLAY), response(ROWS, status="incomplete")]
        )
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "run"
            result = run_recording(api, tone(), out, options())
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["segments"], ROWS)
            self.assertFalse((out / "window-000/final.json").exists())

    def test_budget_does_not_mark_a_tool_request_as_final(self):
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(call=REPLAY)])
        with tempfile.TemporaryDirectory() as folder:
            result = run_recording(api, tone(), Path(folder) / "run", options())
            self.assertEqual(result["status"], "partial")
            self.assertEqual(len(api.requests), 3)

    def test_windows_carry_voice_examples_and_add_offsets(self):
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(ROWS)] * 2)
        with tempfile.TemporaryDirectory() as folder:
            result = run_recording(
                api, tone(4), Path(folder) / "run", options(window_seconds=2)
            )
            self.assertEqual(result["status"], "complete")
            self.assertAlmostEqual(result["segments"][1]["start"], 2.1)
            texts = [x.get("text", "") for x in api.requests[3]["input"][0]["content"]]
            self.assertTrue(any("Voice example for S1" in text for text in texts))

    def test_fractional_windows_stop_at_the_last_audio_frame(self):
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(ROWS)] * 3)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "run"
            result = run_recording(api, tone(7.2), out, options(window_seconds=2.4))
            saved = json.loads((out / "transcript.json").read_text())
            self.assertEqual(saved["status"], "complete")
            self.assertEqual([w["end"] for w in result["windows"]], [2.4, 4.8, 7.2])
            self.assertEqual(len(api.requests), 9)
            self.assertFalse((out / "window-003").exists())

    def test_rejects_windows_shorter_than_one_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "run"
            with self.assertRaisesRegex(ValueError, "one audio frame"):
                run_recording(
                    FakeAPI([]), tone(), out, options(window_seconds=0.75 / 16000)
                )
            self.assertFalse(out.exists())

    def test_rejects_invalid_tool_arguments_and_preserves_overlap(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = AudioTools(tone(), {}, ["replay"], folder)
            for bad in [
                {**REPLAY, "source": "../../secret"},
                {**REPLAY, "start": -1},
                {**REPLAY, "speed": 0},
                {**REPLAY, "gain_db": float("nan")},
            ]:
                with self.assertRaises(ValueError):
                    tools.execute("replay_audio", bad)
        overlap = [*ROWS, {**ROWS[0], "speaker": "S2"}]
        self.assertEqual(validate_segments(overlap, 3), overlap)
        self.assertEqual(next_anchors({}, overlap, 0), {})

    def test_voice_example_does_not_satisfy_target_replay(self):
        example = {**REPLAY, "source": "S1", "start": 0, "end": 1}
        api = FakeAPI(
            [
                response(ROWS),
                response(call=REPLAY),
                response(ROWS),
                response(ROWS),
                response(call=example),
                response(ROWS),
            ]
        )
        with tempfile.TemporaryDirectory() as folder:
            result = run_recording(
                api, tone(4), Path(folder) / "run", options(window_seconds=2)
            )
            self.assertEqual(result["status"], "partial")
            self.assertEqual(
                api.requests[-1]["tool_choice"],
                {"type": "function", "name": "replay_audio"},
            )

    def test_replay_speed_uses_source_seconds_for_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = AudioTools(tone(), {}, ["replay"], folder, max_replay_seconds=2)
            result, audio = tools.execute(
                "replay_audio", {**REPLAY, "start": 0, "end": 2, "speed": 0.8}
            )
            self.assertAlmostEqual(duration(audio), 2.5, delta=0.08)
            self.assertEqual(tools.replay_seconds, 2)
            with self.assertRaises(ValueError):
                tools.execute("replay_audio", REPLAY)


if __name__ == "__main__":
    unittest.main()
