"""Frame validation shared by the mono and stereo PCM16 readers."""

from __future__ import annotations

import wave
from pathlib import Path


def read_pcm16_frames(recording: wave.Wave_read, path: Path) -> bytes:
    """Read the complete data chunk after the caller has checked the format."""
    frame_bytes = recording.getnchannels() * recording.getsampwidth()
    frame_count = recording.getnframes()
    # wave rounds the count down. Request one extra frame to expose any partial
    # final frame inside the data chunk, without reading padding or metadata.
    pcm = recording.readframes(frame_count + 1)
    if not pcm or len(pcm) % frame_bytes:
        raise ValueError(f"Recorded WAV must contain nonempty, complete PCM16 frames: {path}")
    if len(pcm) != frame_count * frame_bytes:
        raise ValueError(f"Recorded WAV frame data is truncated: {path}")
    return pcm
