"""Explicit tools; the model can inspect audio but cannot execute arbitrary code."""

import importlib
import subprocess
import tempfile
from pathlib import Path

from common import (
    SAMPLE_RATE,
    check_span,
    clip_audio,
    digest,
    duration,
    ffmpeg,
    number,
    validate_segments,
)

SEGMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "speaker": {"type": "string"},
        "start": {"type": "number"},
        "end": {"type": "number"},
        "text": {"type": "string"},
    },
    "required": ["speaker", "start", "end", "text"],
    "additionalProperties": False,
}


def tool_schemas(enabled, sources):
    definitions = {
        "replay": (
            "replay_audio",
            "Listen again to TARGET or a labeled voice example. "
            "Times refer to that source. Use speed 1 and gain_db 0 unless a change helps.",
            {
                "source": {"type": "string", "enum": sorted(sources)},
                "start": {"type": "number"},
                "end": {"type": "number"},
                "gain_db": {"type": "number"},
                "speed": {"type": "number"},
            },
        ),
        "vad": (
            "detect_speech",
            "Find likely speech intervals in TARGET; does not identify speakers.",
            {"start": {"type": "number"}, "end": {"type": "number"}},
        ),
        "speakers": (
            "compare_speakers",
            "Compare voices in your current candidate with prior examples "
            "and isolated current turns. Returns similarities, not identities or probabilities.",
            {"segments": {"type": "array", "items": SEGMENT_SCHEMA}},
        ),
        "align": (
            "align_words",
            "Propose timestamps for your current English words, within two seconds "
            "of your estimated intervals. Words and speaker labels stay unchanged.",
            {"segments": {"type": "array", "items": SEGMENT_SCHEMA}},
        ),
    }
    return [
        {
            "type": "function",
            "name": definitions[key][0],
            "description": definitions[key][1],
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": definitions[key][2],
                "required": list(definitions[key][2]),
                "additionalProperties": False,
            },
        }
        for key in enabled
    ]


def check_dependencies(enabled):
    modules = {
        "vad": ["numpy", "torch", "silero_vad", "onnxruntime"],
        "speakers": ["numpy", "torch", "speechbrain"],
        "align": ["numpy", "torch", "torchaudio", "num2words"],
    }
    for name in sorted({name for tool in enabled for name in modules.get(tool, [])}):
        try:
            importlib.import_module(name)
        except (ImportError, OSError) as exc:
            raise RuntimeError(
                "Install optional tools with uv sync --locked --group tools"
            ) from exc


class AudioTools:
    def __init__(
        self, audio, examples, enabled, out, max_calls=24, max_replay_seconds=1440
    ):
        self.sources = {"target": audio, **examples}
        self.enabled = enabled
        self.out = Path(out)
        self.calls = self.replays = self.target_replays = 0
        self.replay_frames = 0
        self.max_calls, self.max_replay_seconds = max_calls, max_replay_seconds
        self.acoustic = None
        self.schemas = tool_schemas(enabled, self.sources)
        self.names = {tool["name"] for tool in self.schemas}

    @property
    def replay_seconds(self):
        return self.replay_frames / SAMPLE_RATE

    def has_replay_budget(self, frames=1):
        return (self.replay_frames + frames) / SAMPLE_RATE <= self.max_replay_seconds

    def execute(self, name, arguments):
        if self.calls >= self.max_calls:
            raise ValueError("Tool-call budget exhausted.")
        self.calls += 1
        if name not in self.names or not isinstance(arguments, dict):
            raise ValueError("Unknown or disabled tool.")
        schema = next(tool for tool in self.schemas if tool["name"] == name)
        if set(arguments) != set(schema["parameters"]["required"]):
            raise ValueError("Tool arguments do not match the declared schema.")
        if name == "replay_audio":
            return self.replay(**arguments)
        if "segments" in arguments:
            validate_segments(arguments["segments"], duration(self.sources["target"]))
        if name == "detect_speech":
            check_span(
                arguments["start"], arguments["end"], duration(self.sources["target"])
            )
        if self.acoustic is None:
            from acoustic_tools import AcousticTools

            self.acoustic = AcousticTools(self.sources)
        return getattr(self.acoustic, name)(**arguments), None

    def replay(self, source, start, end, gain_db, speed):
        if not isinstance(source, str) or source not in self.sources:
            raise ValueError("Choose target or a supplied speaker example.")
        check_span(start, end, duration(self.sources[source]))
        if (
            not number(speed)
            or not 0.5 <= speed <= 2
            or not number(gain_db)
            or not -12 <= gain_db <= 24
        ):
            raise ValueError("Speed must be 0.5–2 and gain_db must be -12–24.")
        raw = clip_audio(self.sources[source], start, end)
        # Count whole source frames before changing playback speed. Subtracting
        # decimal timestamps can leave a fraction of a frame in the budget.
        frames = round(duration(raw) * SAMPLE_RATE)
        if not self.has_replay_budget(frames):
            raise ValueError("Replayed-audio budget exhausted.")
        # Even at speed 1, atempo can drop clips shorter than its analysis window.
        filters = f"volume={gain_db}dB"
        if speed != 1:
            filters += f",atempo={speed}"
        with tempfile.TemporaryDirectory() as folder:
            source_path, output = (
                Path(folder) / "source.wav",
                Path(folder) / "replay.wav",
            )
            source_path.write_bytes(raw)
            subprocess.run(
                [
                    ffmpeg(),
                    "-nostdin",
                    "-v",
                    "error",
                    "-y",
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "wav",
                    "-i",
                    str(source_path),
                    "-af",
                    filters,
                    "-ac",
                    "1",
                    "-ar",
                    str(SAMPLE_RATE),
                    "-c:a",
                    "pcm_s16le",
                    str(output),
                ],
                check=True,
                timeout=60,
                capture_output=True,
            )
            audio = output.read_bytes()
        playback_seconds = duration(audio)
        if playback_seconds <= 0:
            raise ValueError("Replay produced no audio. Try a longer span.")
        relative = f"replays/{self.replays + 1:03d}.wav"
        path = self.out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(audio)
        # Only a saved clip can satisfy the required target replay.
        self.replays += 1
        self.target_replays += int(source == "target")
        self.replay_frames += frames
        return {
            "source": source,
            "start": start,
            "end": end,
            "gain_db": gain_db,
            "speed": speed,
            "playback_seconds": playback_seconds,
            "sha256": digest(audio),
            "file": relative,
            "clock": "source_time = start + playback_time * speed",
        }, audio
