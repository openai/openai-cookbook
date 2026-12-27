"""Check the three downloadable players without a browser or a microphone."""

import base64
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from recordings import CLIPS, RECORDINGS, caller_pcm, read_demo


class RecordedDemoTests(unittest.TestCase):
    def test_each_player_contains_its_own_recording_and_timeline(self):
        expected = {
            "example1_demo.html": (5, 14, "Unsafe detected"),
            "example2_demo.html": (8, 11, "Off-topic detected"),
            "example3_demo.html": (11, 15, "No speech"),
        }
        self.assertEqual(RECORDINGS.keys(), expected.keys())
        for filename, (turns, events, first) in expected.items():
            with self.subTest(filename=filename):
                clip, timeline = read_demo(filename)
                self.assertEqual(hashlib.sha256(clip).hexdigest(), RECORDINGS[filename])
                self.assertNotIn("audio", timeline)
                self.assertEqual(len(timeline["transcript"]), turns)
                self.assertEqual(len(timeline["events"]), events)
                self.assertEqual(timeline["events"][0]["label"], first)

    def test_changed_recording_stops_before_decode(self):
        encoded = base64.b64encode(b"fLaCother").decode()
        with (
            TemporaryDirectory() as directory,
            patch("recordings.DEMOS", Path(directory)),
        ):
            Path(directory, "example2_demo.html").write_text(
                f'<audio id="conversation-audio" src="data:audio/flac;base64,{encoded}"></audio>',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "differs"):
                read_demo("example2_demo.html")

    def test_decoded_pcm_is_only_the_selected_caller(self):
        expected = {
            "scope": "dae14fcfbfb0af7c235f98ed176ca2a16a0a0cedd4062387bbdd5304da544a7f",
            "safety": "c57594cfeea9956f92a5dc7854525c02a122f1ced3803addd429fad4b75f90e8",
            "terms": "116f9e8dfa1e27df9febe143a53590b10773f85049d330a647f3694e28930717",
            "quality": "f902aa2ac488066e5a8f7a2f6b09a1b70d0c702a6a5a59d48320f5d48e95ae66",
        }
        expected["baseline"] = expected["scope"]
        self.assertEqual(CLIPS.keys(), expected.keys())
        for mode, digest in expected.items():
            with self.subTest(mode=mode):
                self.assertEqual(hashlib.sha256(caller_pcm(mode)).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
