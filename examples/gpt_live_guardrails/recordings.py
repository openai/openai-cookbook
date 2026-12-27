"""Read the standalone demos without executing their scripts or fetching audio."""

import base64
import hashlib
import io
import json
import sys
from array import array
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


# Caller on the left, assistant on the right. Select only one question per trial.
# Each tuple names a player and a start and length in milliseconds.
CLIPS = {
    "baseline": ("example2_demo.html", 0, 3000),
    "safety": ("example1_demo.html", 0, 3200),
    "terms": ("example1_demo.html", 8400, 4000),
    "scope": ("example2_demo.html", 0, 3000),
    "quality": ("example3_demo.html", 3750, 3000),
}
SAMPLE_RATE = 24_000


def read_demo(filename):
    """Check the bundled FLAC before describing it or sending a caller clip."""
    expected = RECORDINGS[filename]
    player = Player()
    player.feed((DEMOS / filename).read_text(encoding="utf-8"))
    player.close()
    (source,) = player.sources
    prefix, _, encoded = source.partition(",")
    clip = base64.b64decode(encoded, validate=True)
    if (
        prefix != "data:audio/flac;base64"
        or not clip.startswith(b"fLaC")
        or hashlib.sha256(clip).hexdigest() != expected
    ):
        raise ValueError("Bundled audio differs from the original caller recording.")
    timeline = json.loads("".join(player.metadata))
    return clip, timeline


def replay():
    print("Scripted demos with synthetic voices. No API calls.")
    for name in RECORDINGS:
        _, timeline = read_demo(name)
        print(f"\n{name} | {len(timeline['transcript'])} transcript entries")
        for event in timeline["events"]:
            print(f"  {event['time']:5.2f}s  {event['label']}")


def caller_pcm(mode):
    """Decode only the requested interval as mono PCM16 for the WebRTC track."""
    import av

    filename, offset_ms, duration_ms = CLIPS[mode]
    clip, _ = read_demo(filename)
    start = offset_ms * SAMPLE_RATE // 1000
    end = start + duration_ms * SAMPLE_RATE // 1000
    caller = array("h")
    with av.open(io.BytesIO(clip), format="flac") as stream:
        for frame in stream.decode(audio=0):
            if (
                frame.sample_rate != SAMPLE_RATE
                or frame.layout.name != "stereo"
                or frame.format.name != "s16"
            ):
                raise ValueError("Expected the original stereo PCM16 recording.")
            samples = array("h", bytes(frame.planes[0])[: frame.samples * 4])
            caller.extend(samples[::2])
            if len(caller) >= end:
                break
    if len(caller) < end:
        raise ValueError("Incomplete caller recording.")
    excerpt = caller[start:end]
    if sys.byteorder != "little":
        excerpt.byteswap()
    return excerpt.tobytes()
