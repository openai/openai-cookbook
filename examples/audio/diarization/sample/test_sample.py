"""Offline integration checks with an AMI recording and scripted API responses."""

import base64
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from audio_tools import AudioTools
from common import (
    clip_audio,
    digest,
    duration,
    next_anchors,
    normalize_audio,
    validate_segments,
)
from diarize import run_recording

AMI_CLIP = Path(__file__).resolve().parent / "samples/ami/IS1009a-06m59s-07m15s.wav"


def excerpt(seconds=3):
    return clip_audio(AMI_CLIP.read_bytes(), 0, seconds)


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
    def test_bundled_clip(self):
        inventory = json.loads(
            AMI_CLIP.with_name("manifest.json").read_text(encoding="utf-8")
        )
        (entry,) = [row for row in inventory["files"] if row["id"] == AMI_CLIP.stem]
        self.assertEqual(digest(AMI_CLIP.read_bytes()), entry["audio_sha256"])
        reference = AMI_CLIP.with_suffix(".reference.json")
        self.assertEqual(digest(reference.read_bytes()), entry["reference_sha256"])
        self.assertEqual(duration(normalize_audio(AMI_CLIP)), 16)

    def test_reject_playlists(self):
        with self.assertRaises(ValueError):
            normalize_audio(AMI_CLIP.with_name("manifest.json"))

    def test_unsafe_xml_rejected(self):
        from zipfile import ZipFile

        from defusedxml.common import EntitiesForbidden

        from prepare_ami import read_xml

        with tempfile.TemporaryDirectory() as temp:
            with ZipFile(Path(temp) / "fixture.zip", "w") as archive:
                archive.writestr("safe.xml", "<meeting/>")
                archive.writestr(
                    "bad.xml", '<!DOCTYPE m [<!ENTITY sample "unused">]><m>&sample;</m>'
                )
                self.assertEqual(read_xml(archive, "safe.xml").tag, "meeting")
                with self.assertRaises(EntitiesForbidden):
                    read_xml(archive, "bad.xml")

    def test_failed_save_cannot_satisfy_target_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = AudioTools(excerpt(), {}, ["replay"], folder)
            blocker = Path(folder) / "replays"
            blocker.touch()
            with self.assertRaises(FileExistsError):
                tools.execute("replay_audio", REPLAY)
            self.assertEqual(tools.calls, 1)
            self.assertEqual(tools.target_replays, 0)
            self.assertEqual(tools.replays, 0)
            self.assertEqual(tools.replay_seconds, 0)
            blocker.unlink()
            saved, clip = tools.execute("replay_audio", REPLAY)
            self.assertEqual(saved["file"], "replays/001.wav")
            self.assertEqual((Path(folder) / saved["file"]).read_bytes(), clip)
            self.assertEqual(tools.target_replays, 1)
            self.assertEqual(tools.calls, 2)

    def test_failed_replay_save_requires_budget_for_both_retry_and_review(self):
        write_bytes = Path.write_bytes
        failed = set()

        def fail_first_save(path, data):
            if path.parent.name == "replays" and path not in failed:
                failed.add(path)
                raise OSError("Replay save failed")
            return write_bytes(path, data)

        for limit, model_calls, count, status in (
            (1, 16, 2, "partial"),
            (2, 3, 2, "partial"),
            (2, 16, 4, "complete"),
        ):
            # With no retries left, simulate a model that keeps requesting
            # the forced replay all the way to the model-call limit.
            replies = [response(ROWS)] + [response(call=REPLAY)] * (model_calls - 1)
            if status == "complete":
                replies[3] = response(ROWS)
            api = FakeAPI(replies)
            with (
                self.subTest(tools=limit, calls=model_calls),
                tempfile.TemporaryDirectory() as folder,
            ):
                out = Path(folder) / "run"
                with patch.object(Path, "write_bytes", fail_first_save):
                    result = run_recording(
                        api,
                        excerpt(),
                        out,
                        options(max_tool_calls=limit, max_calls=model_calls),
                    )
                saved = out / "window-000/replays/001.wav"
                self.assertIn(saved, failed)
                self.assertEqual(len(api.requests), count)
                self.assertEqual(result["status"], status)
                self.assertEqual(result["segments"], ROWS)
                self.assertEqual(saved.exists(), status == "complete")
                if status == "complete":
                    self.assertEqual(api.requests[-1]["tool_choice"], "none")
                else:
                    self.assertEqual(result["error"]["type"], "RuntimeError")
                    self.assertFalse((out / "window-000/final.json").exists())

    def test_real_replay_bytes_reach_next_request(self):
        final = [{**ROWS[0], "speaker": "S2"}]
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(final)])
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "run"
            result = run_recording(
                api, excerpt(), out, options(max_tool_calls=1, max_calls=16)
            )
            self.assertEqual(len(api.requests), 3)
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
            result = run_recording(api, excerpt(), out, options())
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["segments"], ROWS)
            self.assertFalse((out / "window-000/final.json").exists())

    def test_budget_does_not_mark_a_tool_request_as_final(self):
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(call=REPLAY)])
        with tempfile.TemporaryDirectory() as folder:
            result = run_recording(api, excerpt(), Path(folder) / "run", options())
            self.assertEqual(result["status"], "partial")
            self.assertEqual(len(api.requests), 3)

    def test_windows_carry_voice_examples_and_add_offsets(self):
        api = FakeAPI([response(ROWS), response(call=REPLAY), response(ROWS)] * 2)
        with tempfile.TemporaryDirectory() as folder:
            result = run_recording(
                api, excerpt(4), Path(folder) / "run", options(window_seconds=2)
            )
            self.assertEqual(result["status"], "complete")
            self.assertAlmostEqual(result["segments"][1]["start"], 2.1)
            texts = [x.get("text", "") for x in api.requests[3]["input"][0]["content"]]
            self.assertTrue(any("Voice example for S1" in text for text in texts))

    def test_rejects_invalid_tool_arguments_and_preserves_overlap(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = AudioTools(excerpt(), {}, ["replay"], folder)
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
                api,
                excerpt(4),
                Path(folder) / "run",
                options(window_seconds=2, max_calls=4),
            )
            self.assertEqual(result["status"], "partial")
            self.assertEqual(len(api.requests), 6)
            self.assertEqual(
                api.requests[-1]["tool_choice"],
                {"type": "function", "name": "replay_audio"},
            )

    def test_speaker_example_exhausting_audio_budget_preserves_second_draft(self):
        target = {**REPLAY, "start": 0, "end": 1}
        # These endpoints span exactly 16,000 frames, but 1.4 - 0.4 is below 1.
        example = {**target, "source": "S1", "start": 0.4, "end": 1.4}
        api = FakeAPI(
            [
                response(ROWS),
                response(call=target),
                response(ROWS),
                response(ROWS),
                response(call=example),
            ]
        )
        with tempfile.TemporaryDirectory() as folder:
            result = run_recording(
                api,
                excerpt(4),
                Path(folder) / "run",
                options(window_seconds=2, max_replay_seconds=1, max_calls=16),
            )
            self.assertEqual(len(api.requests), 5)
            self.assertTrue((Path(folder) / "run/window-001/replays/001.wav").is_file())
            self.assertEqual(result["status"], "partial")
            self.assertEqual(
                [w["status"] for w in result["windows"]], ["complete", "partial"]
            )
            self.assertEqual(len(result["segments"]), 2)

    def test_budget_must_fit_a_whole_source_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = AudioTools(
                excerpt(), {}, ["replay"], folder, max_replay_seconds=1.00001
            )
            tools.execute("replay_audio", {**REPLAY, "start": 0, "end": 1})
            self.assertFalse(tools.has_replay_budget())
            with self.assertRaisesRegex(ValueError, "budget exhausted"):
                tools.execute("replay_audio", {**REPLAY, "start": 0, "end": 0.00006})

    def test_remaining_frames_are_playable_at_normal_speed(self):
        with tempfile.TemporaryDirectory() as folder:
            for frames in (1, 160):
                with self.subTest(frames=frames):
                    seconds = frames / 16_000
                    tools = AudioTools(
                        excerpt(), {}, ["replay"], folder, max_replay_seconds=seconds
                    )
                    self.assertTrue(tools.has_replay_budget())
                    _, audio = tools.execute(
                        "replay_audio", {**REPLAY, "start": 0, "end": seconds}
                    )
                    self.assertEqual(duration(audio), seconds)
                    self.assertFalse(tools.has_replay_budget())

    def test_replay_speed_uses_source_seconds_for_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = AudioTools(excerpt(), {}, ["replay"], folder, max_replay_seconds=2)
            result, audio = tools.execute(
                "replay_audio", {**REPLAY, "start": 0, "end": 2, "speed": 0.8}
            )
            self.assertAlmostEqual(duration(audio), 2.5, delta=0.08)
            self.assertEqual(tools.replay_seconds, 2)
            with self.assertRaises(ValueError):
                tools.execute("replay_audio", REPLAY)


if __name__ == "__main__":
    unittest.main()
