"""Check the three downloadable players without a browser or a microphone."""

import base64
import hashlib
import json
import unittest
from html.parser import HTMLParser
from pathlib import Path

DEMOS = Path(__file__).parent / "recorded-example"
# Each scripted timeline belongs to a specific recording.
RECORDINGS = {
    "example1_demo.html": "3a8916692abb55cfc13313872cf7e9dd938bc5a6449cf954406a342d340f477d",
    "example2_demo.html": "b8f3bb26a7f299e537be10eef5cda2a1e067496d50fe118d21766dd44b427dc5",
    "example3_demo.html": "b41830b6796e654ea0838ea4d3d3eae9941e684ebb2fc7841d67e745a1a73801",
}


class Player(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []
        self.in_recording = False
        self.metadata = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "audio" and attributes.get("id") == "conversation-audio":
            self.sources.append(attributes.get("src", ""))
        if tag == "script" and attributes.get("id") == "recording":
            self.in_recording = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_recording = False

    def handle_data(self, data):
        if self.in_recording:
            self.metadata.append(data)


class RecordedDemoTests(unittest.TestCase):
    def test_each_player_contains_its_own_recording_and_timeline(self):
        for filename, digest in RECORDINGS.items():
            with self.subTest(filename=filename):
                player = Player()
                player.feed((DEMOS / filename).read_text(encoding="utf-8"))
                player.close()
                self.assertEqual(len(player.sources), 1)
                prefix, _, encoded = player.sources[0].partition(",")
                self.assertEqual(prefix, "data:audio/flac;base64")
                clip = base64.b64decode(encoded, validate=True)
                self.assertEqual(clip[:4], b"fLaC")
                self.assertEqual(hashlib.sha256(clip).hexdigest(), digest)
                timeline = json.loads("".join(player.metadata))
                self.assertNotIn("audio", timeline)
                self.assertTrue(timeline["transcript"])
                self.assertTrue(timeline["events"])


if __name__ == "__main__":
    unittest.main()
