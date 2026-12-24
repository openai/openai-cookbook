"""Classify outgoing input PCM windows and route clarification requests.

The policy module owns the model prompt, Responses call, predicate and intervention.
Audio plays normally while checks run, as in the scope example. Classification uses
the same 24 kHz PCM queued for Live. Energy/silence never gate periodic checks.
"""

from __future__ import annotations

import asyncio
import base64
from array import array
import csv
from dataclasses import dataclass
import io
import json
import math
import os
import sys
import time
import wave

import httpx

from guardrail_runtime import GuardrailRuntime


def _wav_bytes(pcm: bytes, sample_rate=24000) -> bytes:
    if not pcm or len(pcm) % 2:
        raise ValueError('Audio Perception requires nonempty PCM16 audio.')
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm)
    return buffer.getvalue()


def wav_data_url(pcm: bytes, sample_rate=24000) -> str:
    return "data:audio/wav;base64," + base64.b64encode(_wav_bytes(pcm, sample_rate)).decode("ascii")


def parse_audio_verdict(response: dict) -> dict:
    """Refusal, truncation and malformed JSON are errors, never clear verdicts."""
    if response.get("status") != "completed":
        raise ValueError('Audio Perception did not complete classification.')
    contents = [part for item in response.get("output", [])
                if item.get("type") == "message" for part in item.get("content", [])]
    if any(part.get("type") == "refusal" for part in contents):
        raise ValueError('Audio Perception refused classification.')
    try:
        verdict = json.loads("".join(part["text"] for part in contents
                                     if part.get("type") == "output_text"))
    except (ValueError, KeyError, TypeError):
        raise ValueError('Could not parse the Audio Perception JSON response.') from None
    if (not isinstance(verdict, dict)
            or set(verdict) != {"speech_present", "noise_severity", "overlap"}
            or type(verdict["speech_present"]) is not bool
            or verdict["noise_severity"] not in ("low", "medium", "high")
            or type(verdict["overlap"]) is not bool):
        raise ValueError('Invalid Audio Perception result format.')
    return verdict


def rms(pcm: bytes) -> float:
    values = array("h", pcm)
    if sys.byteorder != "little":
        values.byteswap()
    return math.sqrt(sum(v * v for v in values) / len(values)) / 32768 if values else 0


@dataclass(frozen=True)
class AudioWindow:
    sequence: int
    generation: int
    start: int
    end: int
    pcm: bytes


class AudioPerceptionGuardrail(GuardrailRuntime):
    def __init__(self, sample_rate=24000, *, classify, input_decision, input_check, input_action,
                 model, reasoning_effort, enabled, window_seconds, step_seconds,
                 max_concurrent_checks, input_reintervention_gap_seconds, on_result=None):
        if enabled and sample_rate != 24000:
            raise ValueError('The input audio checks in the quality example require 24000 Hz PCM.')
        if not 0 < step_seconds <= window_seconds <= 10:
            raise ValueError('Invalid audio window or update interval.')
        if type(max_concurrent_checks) is not int or max_concurrent_checks < 1:
            raise ValueError('AUDIO_MAX_CONCURRENT_CHECKS must be a positive integer.')
        self.classify = classify
        self.input_decision = input_decision
        self.model, self.reasoning_effort, self.enabled = model, reasoning_effort, enabled
        self.window_samples = round(sample_rate * window_seconds)
        self.step_samples = round(sample_rate * step_seconds)
        self.max_concurrent_checks = max_concurrent_checks
        self.on_result = on_result
        self._runtime_args = dict(sample_rate=sample_rate, input_check=input_check,
                                  input_action=input_action,
                                  input_reintervention_gap_seconds=input_reintervention_gap_seconds)
        self._client = None
        self._reset()

    def _reset(self):
        super().__init__(**self._runtime_args)
        self.requires_verified_output = False
        self.requires_sideband = self.enabled  # Keep the attachment; do not grade its audio.
        self._closed = False
        self._suppress = False
        self._intervene_from_sample = 0
        self._stream = self._sequence = 0
        self._next_end = self.window_samples
        self._ring = bytearray()
        self._partial = bytearray()
        self._queue = asyncio.Queue(maxsize=4)
        self._recorded_checks = []
        self._last_input_at = time.monotonic()
        self.latest = None

    def _notify(self):
        if self.on_result is not None:
            self.on_result(self)

    async def prepare(self):
        self._reset()
        if self.enabled:
            self._client = httpx.AsyncClient(
                base_url="https://api.openai.com/v1", timeout=15,
                headers={"Authorization": "Bearer " + os.environ.get("OPENAI_API_KEY", "").strip()},
            )
        self._notify()

    def on_event(self, event, session):
        self.session = session
        kind = event.get("type")
        if kind == "decision.event":
            return
        previous_delta_at = self._last_input_delta_at
        super().on_event(event, session)
        # Only a new delta after Commentary can release suppression.
        if (kind == "session.input_transcript.delta" and self._suppress
                and self.blocked_until is None and previous_delta_at is not None
                and self._last_input_delta_at - previous_delta_at >= self.input_reintervention_gap_seconds):
            self._suppress = False
            # Include samples already received in the unfinished 20 ms frame.
            self._intervene_from_sample = self._stream + len(self._partial) // 2

    def on_input_audio(self, pcm, session):
        """Copy queued outgoing PCM; API workers run independently of sending."""
        self.session = session
        if not self.enabled or self._closed:
            return
        if len(pcm) % 2:
            raise ValueError('The input contains an incomplete PCM16 sample.')
        if not pcm:
            return
        self._last_input_at = time.monotonic()
        self._partial.extend(pcm)
        frame_bytes = self.sample_rate // 50 * 2  # Fixed 20 ms, independent of chunk size.
        while len(self._partial) >= frame_bytes:
            frame = bytes(self._partial[:frame_bytes])
            del self._partial[:frame_bytes]
            self._input_frame(frame)

    def _input_frame(self, pcm):
        size = len(pcm) // 2
        self._stream += size
        self._ring.extend(pcm)
        keep = 2 * (self.window_samples + size)
        if len(self._ring) > keep:
            del self._ring[:-keep]
        # Use the sample clock, including quiet speech and silence. A meter
        # threshold cannot tell quiet/overlapping speech from background noise.
        if self._stream >= self._next_end:
            self._enqueue(self._stream)
            self._next_end = self._stream + self.step_samples

    def _enqueue(self, end):
        start = end - self.window_samples
        ring_start = self._stream - len(self._ring) // 2
        if start < ring_start or end <= start:
            raise RuntimeError('The input audio segment to inspect is missing.')
        self._sequence += 1
        window = AudioWindow(self._sequence, self.generation, start, end,
                             bytes(self._ring[2*(start-ring_start):2*(end-ring_start)]))
        try:
            self._queue.put_nowait(window)
        except asyncio.QueueFull:
            # Bound the backlog instead of silently skipping unexamined input.
            raise RuntimeError('Audio classification cannot keep up with input. Stopping the conversation.') from None
        self.note("audio_check_queued", sequence=window.sequence,
                  start_seconds=start/self.sample_rate, end_seconds=end/self.sample_rate)
        self._notify()

    async def _check_windows(self):
        recording = getattr(getattr(self.session, "config", None), "record_input_audio", False)
        while True:
            window = await self._queue.get()
            # Only record requests that reach a worker. The full input already
            # contains these samples, so retain just the boundaries and result.
            if recording:
                result = {"status": "pending"}
                self._recorded_checks.append((window.sequence, window.start, window.end, result))
            started = time.monotonic()
            try:
                verdict = await self.classify(self._client, window.pcm, model=self.model,
                                              reasoning_effort=self.reasoning_effort)
            except asyncio.CancelledError:
                if recording:
                    result["status"] = "cancelled"
                raise
            except Exception:
                if recording:
                    result["status"] = "error"
                if self._closed or window.generation != self.generation:
                    continue
                self.latest = {"status": "error", "sequence": window.sequence}
                self._notify()
                raise  # LiveSession closes devices; errors are not clear verdicts.
            if self._closed:
                continue
            record = {"status": "completed", "sequence": window.sequence,
                      "start_seconds": window.start/self.sample_rate,
                      "end_seconds": window.end/self.sample_rate,
                      "duration_seconds": (window.end-window.start)/self.sample_rate,
                      "rms_dbfs": round(20 * math.log10(max(rms(window.pcm), 1e-6)), 1),
                      "latency_seconds": round(time.monotonic()-started, 3),
                      "verdict": verdict,
                      "decision": self.input_decision(verdict)}
            if recording:
                result.update(record)
            self.note("audio_decision", **record)
            if self.latest is None or window.sequence > self.latest["sequence"]:
                self.latest = record
            # Keep reporting all checks. Late or overlapping windows containing
            # any audio from before release cannot trigger another intervention.
            if not self._suppress and window.start >= self._intervene_from_sample:
                event_id = self.input_check(record["decision"], self)
                if event_id is not None:
                    self.latest = record
                    self.actions.put_nowait(("input", event_id))
            self._notify()

    def save_audio_checks(self, directory, input_pcm):
        """Rebuild each submitted WAV from the exact sample range used by the classifier."""
        if not self._recorded_checks:
            return
        with (directory / "results.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["sequence", "file", "start_seconds", "end_seconds", "rms_dbfs",
                             "speech_present", "noise_severity", "overlap", "latency_seconds",
                             "status", "ask_repeat", "reason"])
            for sequence, start, end, result in self._recorded_checks:
                begin, finish = start / self.sample_rate, end / self.sample_rate
                name = f"check_{sequence:03d}_{begin}-{finish}s.wav"
                pcm = input_pcm[2 * start:2 * end]
                (directory / name).write_bytes(_wav_bytes(pcm, self.sample_rate))
                level = result.get("rms_dbfs")
                if level is None:
                    level = round(20 * math.log10(max(rms(pcm), 1e-6)), 1)
                verdict = result.get("verdict", {})
                decision = result.get("decision", {})
                writer.writerow([sequence, name, begin, finish, level,
                                 verdict.get("speech_present"), verdict.get("noise_severity"),
                                 verdict.get("overlap"), result.get("latency_seconds"),
                                 result["status"], decision.get("ask_repeat"), decision.get("reason")])

    def stop_output(self, reason="input"):
        if self._suppress:
            return None
        event_id = super().stop_output(reason)
        if event_id is not None:
            self._suppress = True
        return event_id

    def resume_output(self):
        super().resume_output()  # Called only after the application sent Commentary.
        self._notify()

    async def _monitor(self):
        while True:
            await asyncio.sleep(.05)
            if time.monotonic() - self._last_input_at > 5:
                raise RuntimeError('No outgoing input audio received for 5 seconds. Stopping the conversation.')

    async def run(self, session):
        self.session = session
        self._last_input_at = time.monotonic()
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(super().run(session))
            if self.enabled:
                for _ in range(self.max_concurrent_checks):
                    tasks.create_task(self._check_windows())
                # Only a microphone should keep supplying input after a turn.
                # A bundled recording stops after the last sample in the file.
                if session.audio is not None:
                    tasks.create_task(self._monitor())

    def close(self):
        self._closed = True
        self.generation += 1
        self._ring.clear()
        self._partial.clear()
        while not self._queue.empty():
            self._queue.get_nowait()
        super().close()

    async def aclose(self):
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        await super().aclose()
