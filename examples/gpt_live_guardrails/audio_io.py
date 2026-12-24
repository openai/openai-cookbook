"""Local microphone capture and continuous PCM16 playback for Jupyter.

These devices belong to the machine running the Python kernel, not the browser.
"""

from __future__ import annotations

import asyncio
import math
import queue
import threading
import time

import sounddevice as sd

from audio_activity import AudioActivity


def list_audio_devices() -> list[dict]:
    """List devices without opening or recording from the microphone."""
    return [{**dict(device), "index": i} for i, device in enumerate(sd.query_devices())]


class LocalAudio:
    """Bridge PortAudio callbacks to an asyncio WebRTC client.

    PCM is mono, signed 16-bit, little-endian. There is no echo cancellation;
    use headphones. Queues are bounded and a backlog stops the session instead
    of silently dropping speech or allowing playback latency to grow forever.

    Activity thresholds and silence_hold_seconds only control the UI indicators.
    Their defaults live here, separate from API turn detection and guardrail resets.
    """

    def __init__(
        self,
        sample_rate: int = 24000,
        input_device: int | str | None = None,
        output_device: int | str | None = None,
        block_ms: int = 20,
        max_buffer_seconds: float = 3.0,
        playback_buffer_seconds: float = 0.0,
        input_activity_threshold_dbfs: float = -42,
        output_activity_threshold_dbfs: float = -50,
        silence_hold_seconds: float = 0.45,
    ) -> None:
        if sample_rate not in (16000, 24000):
            raise ValueError("sample_rate must be 16000 or 24000")
        if block_ms <= 0 or max_buffer_seconds <= 0:
            raise ValueError("Audio buffer sizes must be positive")
        if (isinstance(playback_buffer_seconds, bool)
                or not isinstance(playback_buffer_seconds, (int, float))
                or not math.isfinite(playback_buffer_seconds) or playback_buffer_seconds < 0):
            raise ValueError('Set OUTPUT_INITIAL_BUFFER_SECONDS to a finite, nonnegative number of seconds.')
        self.sample_rate = sample_rate
        self.input_device = input_device
        self.output_device = output_device
        self.block_frames = sample_rate * block_ms // 1000
        self._capture: queue.Queue[bytes] = queue.Queue(
            maxsize=max(1, int(max_buffer_seconds * 1000 / block_ms))
        )
        self._playback = bytearray()
        self._prebuffer_bytes = math.ceil(playback_buffer_seconds * sample_rate) * 2
        self._playback_started = self._prebuffer_bytes == 0
        # Keep the existing backlog allowance in addition to the intentional delay.
        self._max_playback_bytes = self._prebuffer_bytes + int(max_buffer_seconds * sample_rate) * 2
        self._lock = threading.Lock()
        self._input = None
        self._output = None
        self.running = False
        self.error: str | None = None
        self._input_activity = AudioActivity(
            sample_rate, input_activity_threshold_dbfs, silence_hold_seconds)
        self._output_activity = AudioActivity(
            sample_rate, output_activity_threshold_dbfs, silence_hold_seconds)

    def check_devices(self) -> None:
        """Validate format and device availability before opening an API session."""
        if not list_audio_devices():
            raise RuntimeError(
                'No audio devices found. Run Jupyter on a computer with a microphone and speakers.'
            )
        for check, device in (
            (sd.check_input_settings, self.input_device),
            (sd.check_output_settings, self.output_device),
        ):
            check(device=device, channels=1, dtype="int16", samplerate=self.sample_rate)

    def start(self) -> None:
        if self.running:
            raise RuntimeError("Audio is already running")
        self.check_devices()
        self.error = None
        self._input_activity.reset()
        self._output_activity.reset()
        self.clear_playback()
        while not self._capture.empty():
            self._capture.get_nowait()
        try:
            self._output = sd.RawOutputStream(
                samplerate=self.sample_rate, channels=1, dtype="int16",
                device=self.output_device, blocksize=self.block_frames,
                callback=self._output_callback,
            )
            self._input = sd.RawInputStream(
                samplerate=self.sample_rate, channels=1, dtype="int16",
                device=self.input_device, blocksize=self.block_frames,
                callback=self._input_callback,
            )
            self.running = True
            self._output.start()
            self._input.start()
        except BaseException:
            self.stop()
            raise

    def _input_callback(self, data, frames, timing, status) -> None:
        # Only stop() owns PortAudio shutdown. Returning paAbort from this
        # callback can race with stream.abort(): CoreAudio then stops the same
        # stream from its IO thread and the notebook thread and can deadlock.
        # On failure, discard input until read() reports it to the session.
        if not self.running or self.error:
            return
        if status.input_overflow:
            self.error = 'Microphone input was lost. Check your audio devices and computer load.'
            return
        try:
            pcm = bytes(data)
            self._capture.put_nowait(pcm)
            self._input_activity.push(pcm)
        except queue.Full:
            self.error = 'The microphone send queue is full. The network or kernel is falling behind.'
            return

    def _output_callback(self, outdata, frames, timing, status) -> None:
        # No disk, network, logging, or model calls in the audio callback.
        outdata[:] = bytes(len(outdata))
        if not self.running:
            return
        with self._lock:
            if not self._playback_started and len(self._playback) >= self._prebuffer_bytes:
                self._playback_started = True
            if self._playback_started:
                count = min(len(outdata), len(self._playback))
                outdata[:count] = bytes(self._playback[:count])
                del self._playback[:count]
        # Meter what is submitted for playback, including silence, not what
        # arrived over the network. Account for the device's scheduled latency.
        delay = 0.0 if timing is None else max(
            0.0, timing.outputBufferDacTime - timing.currentTime)
        self._output_activity.push(bytes(outdata), at=time.monotonic() + delay)

    def activity_snapshot(self) -> dict:
        """Sample both meters from the notebook/event-loop thread only."""
        now = time.monotonic()
        return {
            "input": self._input_activity.snapshot(now=now),
            "output": self._output_activity.snapshot(now=now),
        }

    async def read(self) -> bytes:
        while self.running:
            if self.error:
                raise RuntimeError(self.error)
            if not self._input.active or not self._output.active:
                raise RuntimeError('The audio device stream stopped. Reconnect to continue.')
            try:
                return self._capture.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.005)
        raise RuntimeError("Audio is stopped")

    def play(self, pcm: bytes) -> None:
        """Enqueue PCM; the callback waits for the initial buffer before consuming it."""
        if len(pcm) % 2:
            raise ValueError("PCM16 audio must contain complete 2-byte samples")
        if not self.running:
            return
        with self._lock:
            if len(self._playback) + len(pcm) > self._max_playback_bytes:
                raise RuntimeError('The audio playback queue is full. Stopping the session.')
            self._playback.extend(pcm)

    def clear_playback(self) -> None:
        """Discard queued audio and require the configured initial reserve again.

        Guardrail recovery waits for new playable PCM, including silence, to
        refill that reserve. A zero-second reserve still resumes immediately.
        Audio already emitted by the device is irreversible.
        """
        with self._lock:
            self._playback.clear()
            self._playback_started = self._prebuffer_bytes == 0

    def stop(self) -> None:
        """Stop capture/playback immediately, independently of API finalization."""
        self.running = False
        self.clear_playback()
        for name in ("_input", "_output"):
            stream = getattr(self, name)
            if stream is not None:
                try:
                    stream.abort()
                except Exception as exc:
                    self.error = f'Stopping audio: {type(exc).__name__}'
                finally:
                    try:
                        stream.close()
                    except Exception as exc:
                        self.error = f'Releasing audio: {type(exc).__name__}'
                    finally:
                        setattr(self, name, None)
        self._input_activity.reset()
        self._output_activity.reset()
