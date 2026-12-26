"""Bounded PCM metering for a UI, independent of API turn boundaries.

Audio callbacks only enqueue short PCM blocks. RMS calculation happens when the
application samples the meter, never on the PortAudio callback thread.
"""

from __future__ import annotations

from array import array
from collections import deque
import math
import sys
import threading
import time


class AudioActivity:
    """An energy threshold plus a silence hold, not a semantic speech detector."""

    def __init__(self, sample_rate: int, threshold_dbfs: float = -42,
                 silence_seconds: float = 0.45) -> None:
        if sample_rate <= 0 or not -96 <= threshold_dbfs <= 0:
            raise ValueError("Invalid sample rate or activity threshold")
        if not 0 < silence_seconds <= 5:
            raise ValueError("silence_seconds must be between 0 and 5")
        self.sample_rate = sample_rate
        self.threshold = 10 ** (threshold_dbfs / 20)
        self.silence_seconds = silence_seconds
        self._pending = deque(maxlen=100)
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._pending.clear()
        self._last_signal_end = float("-inf")
        self._last_level_at = float("-inf")
        self._level = 0.0
        self._has_activity = False
        self._has_signal = False

    def push(self, pcm: bytes, *, at: float | None = None) -> None:
        """Queue a block at its local capture/playback time (monotonic seconds)."""
        if pcm:
            with self._lock:
                self._pending.append((time.monotonic() if at is None else at, pcm))

    def snapshot(self, *, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        blocks = []
        with self._lock:
            while self._pending and self._pending[0][0] <= now:
                blocks.append(self._pending.popleft())
        peak = 0.0
        fresh = False
        for at, pcm in blocks:
            samples = array("h", pcm)
            if sys.byteorder != "little":
                samples.byteswap()
            rms = math.sqrt(sum(value * value for value in samples) / len(samples)) / 32768
            self._has_signal |= rms > 0
            end = at + len(samples) / self.sample_rate
            if rms >= self.threshold:
                self._last_signal_end = end
                self._has_activity = True
            # Stale blocks must not light up the meter after a delay on the main thread.
            if now - end <= 0.15:
                peak = max(peak, rms)
                fresh = True
        if fresh:
            dbfs = 20 * math.log10(max(peak, 1e-6))
            self._level = max(0.0, min(1.0, (dbfs + 60) / 60))
            self._last_level_at = now
        elif now - self._last_level_at > 0.15:
            self._level = 0.0
        return {
            "level": self._level,
            "active": now - self._last_signal_end < self.silence_seconds,
            "has_activity": self._has_activity,
            "has_signal": self._has_signal,
        }
