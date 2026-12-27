"""Audio preparation, transcript validation, and speaker examples."""

import base64
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

SAMPLE_RATE = 16_000


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def log_event(path, **event):
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")


def frame_info(audio):
    with wave.open(io.BytesIO(audio)) as wav:
        return wav.getnframes(), wav.getframerate()


def duration(audio):
    frames, sample_rate = frame_info(audio)
    return frames / sample_rate


def ffmpeg():
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("Install FFmpeg and add it to PATH.")
    return str(Path(executable).resolve(strict=True))


def normalize_audio(path):
    path = Path(path).resolve(strict=True)
    formats = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov", ".flac": "flac"}
    if not path.is_file() or path.suffix.lower() not in formats:
        raise ValueError("Choose a local WAV, MP3, M4A or FLAC file.")
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "audio.wav"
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
                formats[path.suffix.lower()],
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                str(target),
            ],
            check=True,
            timeout=300,
            capture_output=True,
        )
        audio = target.read_bytes()
    if duration(audio) <= 0:
        raise ValueError("The recording is empty.")
    return audio


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def check_span(start, end, length):
    if not all(number(v) for v in (start, end)) or not 0 <= start < end <= length:
        raise ValueError(
            "Expected finite times satisfying 0 <= start < end <= duration."
        )


def clip_audio(audio, start, end):
    check_span(start, end, duration(audio))
    with wave.open(io.BytesIO(audio)) as source:
        rate = source.getframerate()
        left, right = round(start * rate), round(end * rate)
        if right <= left:
            raise ValueError("The requested clip is shorter than one audio sample.")
        source.setpos(left)
        frames = source.readframes(right - left)
        output = io.BytesIO()
        with wave.open(output, "wb") as target:
            target.setparams(source.getparams())
            target.writeframes(frames)
    return output.getvalue()


def audio_item(audio):
    return {
        "type": "input_audio",
        "audio_url": "data:audio/wav;base64," + base64.b64encode(audio).decode("ascii"),
    }


def text_item(text):
    return {"type": "input_text", "text": text}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_segments(segments, length):
    if not isinstance(segments, list) or len(segments) > 1000:
        raise ValueError("Expected a list of at most 1,000 segments.")
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError("Every segment must be an object.")
        if set(segment) != {"speaker", "start", "end", "text"}:
            raise ValueError("Every segment needs speaker, start, end, and text only.")
        if not isinstance(segment["speaker"], str) or not re.fullmatch(
            r"S[1-9][0-9]*", segment["speaker"]
        ):
            raise ValueError("Use anonymous speaker IDs such as S1 and S2.")
        if not isinstance(segment["text"], str) or not segment["text"].strip():
            raise ValueError("Every speech segment needs nonempty text.")
        check_span(segment["start"], segment["end"], length)
    # Overlapping intervals are valid; never force speakers into a single timeline.
    return segments


def parse_transcript(text, length):
    result = json.loads(text)
    if not isinstance(result, dict) or set(result) != {"segments"}:
        raise ValueError("Expected a JSON object containing only segments.")
    return validate_segments(result["segments"], length)


def offset_segment(segment, window_start, window_end):
    """Translate a window-local segment without rounding its interior timestamps."""
    end = window_start + segment["end"]
    # Two separately rounded durations can sum to the float just past the
    # frame boundary. Leave larger errors visible to the evaluator.
    if window_end is not None and end == math.nextafter(window_end, math.inf):
        end = window_end
    return {**segment, "start": window_start + segment["start"], "end": end}


def next_anchors(anchors, segments, offset):
    """Retain the first isolated voice example for each predicted speaker."""
    choices = {}
    for segment in segments:
        start, end = segment["start"], segment["end"]
        if end - start < 1 or any(
            other["speaker"] != segment["speaker"]
            and other["start"] < end
            and other["end"] > start
            for other in segments
        ):
            continue
        label = segment["speaker"]
        size = min(end - start, 5)
        if label not in choices or size > choices[label][0]:
            choices[label] = (size, offset + start, offset + start + size)
    result = dict(anchors)
    for label, (_, start, end) in choices.items():
        result.setdefault(label, (start, end))
    return result
