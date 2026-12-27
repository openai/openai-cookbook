"""GPT-Live WebRTC transport. Guardrails use optional application hooks.

Start the session with await session.start(). After setup, a managed
background task streams audio. ``await session.stop()`` closes the live session.
"""

from __future__ import annotations

import asyncio
import base64
from collections import Counter, deque
from copy import deepcopy
from dataclasses import KW_ONLY, dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import struct
import time
from typing import TYPE_CHECKING
import uuid
import wave

from websockets.asyncio.client import connect as sideband_connect

from live_webrtc import connect
from responses_delegation import ResponsesDelegations

if TYPE_CHECKING:
    from audio_io import LocalAudio


LIVE_URL = "wss://api.openai.com/v1/live/sessions"


@dataclass(frozen=True)
class LiveConfig:
    model: str
    voice: str
    sample_rate: int = 24000
    instructions: str = ""  # Complete frontend prompt, passed unchanged by the application.
    _: KW_ONLY
    max_duration_seconds: float
    backend_model: str
    backend_timeout_seconds: float
    backend_instructions: str = ""  # Required by LiveSession, unused by WebRTC alone.
    startup_timeout_seconds: float = 25
    close_timeout_seconds: float = 15
    record_audio: bool = False
    record_input_audio: bool = False
    triggers: tuple[dict, ...] = ()

    def __post_init__(self) -> None:
        if self.sample_rate not in (16000, 24000):
            raise ValueError("sample_rate must be 16000 or 24000")
        if min(self.max_duration_seconds, self.startup_timeout_seconds,
               self.close_timeout_seconds, self.backend_timeout_seconds) <= 0:
            raise ValueError("Session time limits must be positive")
        if not self.backend_model.strip():
            raise ValueError("Configure the Responses backend model.")

    def session_payload(self) -> dict:
        payload = {
            "model": self.model,
            "instructions": self.instructions,
            "audio": {
                "output": {"voice": self.voice},
            },
            "store": False,
            "delegation": {"type": "client"},
        }
        if self.triggers:
            payload["triggers"] = deepcopy(list(self.triggers))
        return payload


class LiveSession:
    def __init__(self, config: LiveConfig,
                 audio: LocalAudio | None = None, *, hooks=None) -> None:
        """Optional guardrail hooks own output playback and application workers.

        on_event(event, session) and on_audio(pcm, event, session) must be fast,
        synchronous callbacks. Optional prepare() checks dependencies before connecting.
        run(session) owns asynchronous work; close()
        invalidates pending work synchronously. A hook failure stops the session.
        Optional aclose() releases asynchronous resources, even on startup failure.
        With hooks, decoded output is NEVER automatically played by this client.
        """
        if not isinstance(config.backend_instructions, str) or not config.backend_instructions.strip():
            raise ValueError("Set BACKEND_INSTRUCTIONS before starting a live session.")
        self.config = config
        if audio is not None and audio.sample_rate != self.config.sample_rate:
            raise ValueError("Audio device and session sample rates must match")
        self.audio = audio
        self.hooks = hooks
        self.state = "idle"
        self._runner = None
        self._ws = None
        self._api_key = ""
        self._reset()

    def _reset(self) -> None:
        self.session_id = None
        self.last_error = None
        self.last_api_error = None
        self.close_error = None
        self.usage = None
        self.close_confirmed = False
        self.stop_reason = None
        self.input_transcript = ""
        self.output_transcript = ""
        self.received_audio_bytes = 0
        self.audible_output = False
        self.sent_audio_bytes = 0
        self.recording_truncated = False
        self._input_pcm = bytearray()
        self.input_recording_dir = None
        self._output_pcm = bytearray()
        # Counters survive eviction from the bounded event log.
        self.event_counts = Counter()
        self.interventions = Counter()
        self._events = deque(maxlen=2000)
        # Keep control events separately so audio/transcript bursts cannot evict
        # the events shown in the session timeline. Payloads stay in _events.
        self._timeline_events = deque(maxlen=500)
        self._event_count = 0
        self._started_at = time.monotonic()
        self._stop_requested = asyncio.Event()
        self._closed = asyncio.Event()
        self._verified_ready = asyncio.Event()
        self._media_ready = asyncio.Event()
        self.delegations = ResponsesDelegations(self)

    def cancel_delegations(self, reason="guardrail"):
        """Immediately invalidate all pending answers and request cancellation."""
        self.delegations.cancel_all(reason)

    def _safe(self, text: str) -> str:
        return text.replace(self._api_key, "[redacted]") if self._api_key else text

    def _log(self, event: dict) -> None:
        entry = dict(event)
        if entry.get("type") == "session.output_audio.delta":
            entry = {"type": entry["type"], "encoded_characters": len(entry.get("delta", ""))}
        elif entry.get("type") == "session.input_audio.append":
            # Reflected input is transient guardrail input, never a base64 log entry.
            entry = {"type": entry["type"], "encoded_characters": len(entry.get("audio", ""))}
        entry = json.loads(self._safe(json.dumps(entry, ensure_ascii=False)))
        entry["local_elapsed_seconds"] = round(time.monotonic() - self._started_at, 3)
        self._events.append(entry)
        self._event_count += 1
        kind = entry.get("type", "")
        if (kind and "delta" not in kind.split(".")
                and kind not in {"session.input_audio.append", "decision.event"}
                and entry.get("direction") != "application"):
            self._timeline_events.append({
                "type": kind,
                "local_elapsed_seconds": entry["local_elapsed_seconds"],
            })

    def record_event(self, event: dict) -> None:
        """Record an application decision alongside transport events."""
        self.event_counts[event["type"]] += 1
        if event.get("type") == "guardrail.blocked":
            self.interventions[event.get("reason")] += 1
            self.audible_output = False
        self._log({**event, "direction": "application"})

    async def start(self) -> None:
        """Return once audio is running. No asyncio.run() or nested event loop."""
        if self._runner is not None and not self._runner.done():
            raise RuntimeError('Stop the existing session with await session.stop().')
        self._reset()
        self.state = "starting"
        self._api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        try:
            if not self._api_key:
                raise RuntimeError('OPENAI_API_KEY is not set in the environment.')
            if self.audio is not None:
                self.audio.check_devices()
        except Exception as exc:
            self.last_error = self._safe(f'{type(exc).__name__}: {exc}')
            self.state = "failed"
            self._api_key = ""
            raise RuntimeError(self.last_error) from None
        self._ready = asyncio.get_running_loop().create_future()
        self._runner = asyncio.create_task(self._run(), name="gpt-live-session")
        try:
            await asyncio.shield(self._ready)
        except BaseException:
            self._stop_requested.set()
            if not self._ready.done():
                self._ready.cancel()
            if not self._runner.done():
                self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)
            raise

    async def _send(self, event: dict) -> None:
        if self._ws is None:
            raise RuntimeError("GPT-Live is not connected")
        await self._ws.send(json.dumps(event, ensure_ascii=False))

    async def send_pcm(self, pcm: bytes) -> None:
        """Send raw PCM16; programmatic sources must pace chunks in real time."""
        if self.state != "running":
            raise RuntimeError("Session is not running")
        if not pcm or len(pcm) % 2:
            raise ValueError("Send nonempty raw PCM16 bytes, without a WAV header")
        await self._ws.send_pcm(pcm)
        self.sent_audio_bytes += len(pcm)
        if self.config.record_input_audio:
            self._input_pcm.extend(pcm)
        on_input_audio = getattr(self.hooks, "on_input_audio", None)
        if on_input_audio is not None:
            # Only copy/window the queued PCM here; never await a classifier.
            on_input_audio(pcm, self)

    async def send_event(self, event: dict) -> str:
        """Send a control event. Acceptance is asynchronous.

        Returning an event ID means sent, not accepted. Inspect the corresponding
        server event or error in recent_events() before treating a command as applied.
        """
        if self.state != "running":
            raise RuntimeError("Session is not running")
        if event.get("type") in ("session.start", "session.close"):
            raise ValueError("Use start() and stop() for session lifecycle")
        event = dict(event)
        event.setdefault("event_id", str(uuid.uuid4()))
        if event.get("type") == "session.instructions.append" and event.get("delegation_id") is None:
            self.delegations.steering = event.get("content", "")
        await self._send(event)
        self._log({**event, "direction": "outgoing"})
        return event["event_id"]

    def _record_output_audio(self, pcm):
        # A continuous WebRTC stream includes silence. Count a signal only
        # after the most recent intervention, without retaining an audio copy.
        if not self.audible_output:
            self.audible_output = any(abs(x) > 128 for x, in struct.iter_unpack("<h", pcm))
        if self.config.record_audio:
            # Keep at most ten minutes of received audio in memory.
            remaining = max(0, 600 * self.config.sample_rate * 2 - len(self._output_pcm))
            self._output_pcm.extend(pcm[:remaining])
            self.recording_truncated |= len(pcm) > remaining

    def publish_verified_output(self, text, pcm, *, checked=True):
        """Publish checked text/audio or explicitly permitted transcript-free audio."""
        if self.state != "running":
            return
        self.output_transcript += text
        self.delegations.add_text("assistant", text)
        if pcm and self.audio is not None:
            self.audio.play(pcm)
        self._record_output_audio(pcm)
        self.record_event({"type": "guardrail.output_released", "delta": text,
                           "audio_bytes": len(pcm), "checked": checked})

    async def _receive_verified(self):
        """Keep Sideband attached; consume media only for the output gate."""
        # The WebRTC audio track is drained without playback when this gate is on.
        async with sideband_connect(
            f'{LIVE_URL}/{self.session_id}/attach',
            additional_headers={"Authorization": f'Bearer {self._api_key}'},
            open_timeout=self.config.startup_timeout_seconds, close_timeout=5,
            max_size=4 * 1024 * 1024, compression=None,
        ) as ws:
            self._verified_ready.set()
            await self._media_ready.wait()
            seen = set()
            async for raw in ws:
                event = json.loads(raw)
                if event.get("type") == "error":
                    self._handle(event)
                if not getattr(self.hooks, "requires_verified_output", False):
                    continue  # The quality check grades outgoing PCM; reflected media is not used.
                if event.get("type") not in {"session.output_audio.delta", "session.output_transcript.delta"}:
                    continue
                if event["type"] == "session.output_audio.delta" and event.get("delta") == "":
                    continue  # Empty payloads neither play nor reserve a replay identity.
                identity = event.get("event_id") or (event["type"], event.get("start_ms"), event.get("end_ms"))
                if identity in seen:
                    continue
                seen.add(identity)
                self._handle(event, verified_source=True)
            if not self._closed.is_set():
                raise RuntimeError('The guardrail Sideband connection closed.')

    def _handle(self, event: dict, *, verified_source=False) -> None:
        gated = bool(getattr(self.hooks, "requires_verified_output", False))
        if event.get("type") == "session.input_audio.append":
            return  # Input checks use outgoing PCM, never a reflected duplicate.
        output_media = event.get("type") in {"session.output_audio.delta", "session.output_transcript.delta"}
        if gated and output_media and not verified_source:
            return
        # Interventions discard output before subtitles, recording and playback.
        discard = getattr(self.hooks, "discard_output", None)
        if discard is not None and discard(event):
            return
        if not (gated and output_media):
            self._log(event)
        kind = event.get("type")
        if kind == "session.started":
            self.session_id = event.get("session", {}).get("id") or event.get("session_id")
        elif kind == "session.closed":
            self.close_confirmed = True
            self.usage = event.get("usage")
            self._closed.set()
        elif kind == "error":
            detail = event.get("error", {})
            if self.last_api_error is None:
                self.last_api_error = json.loads(self._safe(json.dumps(detail)))
            raise RuntimeError(self._safe(
                f"GPT-Live: {detail.get('code', 'error')}: {detail.get('message', 'Request failed')}"
            ))
        elif kind == "session.input_transcript.delta":
            self.input_transcript += event.get("delta", "")
        elif kind == "session.output_transcript.delta":
            if not gated:
                self.output_transcript += event.get("delta", "")
        elif kind == "session.output_audio.delta":
            pcm = base64.b64decode(event["delta"], validate=True)
            if len(pcm) % 2:
                raise ValueError("Received incomplete PCM16 sample")
            if not pcm:
                return
            self.received_audio_bytes += len(pcm)
            if self.state != "running":
                return  # Never play late audio while closing.
            if not gated:
                self._record_output_audio(pcm)
            if self.hooks is not None:
                self.hooks.on_audio(pcm, event, self)
            elif self.audio is not None:
                self.audio.play(pcm)
        self.delegations.on_event(event)
        if self.hooks is not None:
            self.hooks.on_event(event, self)

    async def _receive(self) -> None:
        async for raw in self._ws:
            self._handle(json.loads(raw))
            if self._closed.is_set():
                return
        if not self._closed.is_set():
            raise RuntimeError('The connection closed before session.closed was received.')

    async def _microphone(self) -> None:
        while self.state == "running":
            await self.send_pcm(await self.audio.read())

    async def _receive_close(self) -> None:
        """Collect the close ACK after the normal receiver has stopped or failed.

        Audio and classification workers are already stopped. Late media and
        decisions must not restart playback or enqueue another intervention.
        """
        async for raw in self._ws:
            event = json.loads(raw)
            kind = event.get("type")
            if kind == "session.closed":
                self._handle(event)
                return
            if kind == "session.usage.updated":
                self._log(event)
            elif kind == "error":
                try:
                    self._handle(event)
                except RuntimeError as exc:
                    self.last_error = self.last_error or self._safe(f'{type(exc).__name__}: {exc}')
        raise RuntimeError('The connection closed before session.closed was received.')

    async def _run(self) -> None:
        receiver = None
        workers = []
        started = False
        try:
            prepare = getattr(self.hooks, "prepare", None)
            if prepare is not None:
                await prepare()
            if self._stop_requested.is_set():
                return
            gated = bool(getattr(self.hooks, "requires_verified_output", False))
            needs_sideband = gated or bool(getattr(self.hooks, "requires_sideband", False))
            async with connect(self.config, self._api_key, receive_audio=not gated) as ws:
                self._ws = ws
                try:
                    # HTTP already started this WebRTC session; never send session.start.
                    async with asyncio.timeout(self.config.startup_timeout_seconds):
                        while not started:
                            event = json.loads(await ws.recv())
                            self._handle(event)
                            if self._closed.is_set():
                                raise RuntimeError("Session closed during startup")
                            started = event.get("type") == "session.started"
                    receiver = asyncio.create_task(self._receive(), name="gpt-live-receive")
                    if self._stop_requested.is_set():
                        return
                    if needs_sideband:
                        sideband = asyncio.create_task(
                            self._receive_verified(), name="gpt-live-verified-output")
                        ready = asyncio.create_task(self._verified_ready.wait())
                        workers.extend([sideband, ready])
                        done, _ = await asyncio.wait(
                            [sideband, ready, receiver],
                            timeout=self.config.startup_timeout_seconds,
                            return_when=asyncio.FIRST_COMPLETED)
                        if sideband in done:
                            try:
                                sideband.result()
                            except Exception as exc:
                                raise RuntimeError(f'Guardrail Sideband connection: {exc}') from None
                            raise RuntimeError('The Sideband connection closed before startup.')
                        if receiver in done:
                            receiver.result()
                            raise RuntimeError('The WebRTC connection closed while preparing Sideband.')
                        if ready not in done:
                            raise RuntimeError('The guardrail Sideband connection timed out.')
                    if self._stop_requested.is_set():
                        return
                    if self.audio is not None:
                        self.audio.start()
                    self.state = "running"
                    self._media_ready.set()
                    stop_wait = asyncio.create_task(self._stop_requested.wait())
                    deadline = asyncio.create_task(asyncio.sleep(self.config.max_duration_seconds))
                    workers = [worker for worker in workers if not worker.done()]
                    workers.extend([stop_wait, deadline])
                    workers.append(asyncio.create_task(
                        self.delegations.run(), name="gpt-live-backend"))
                    if self.hooks is not None:
                        workers.append(asyncio.create_task(
                            self.hooks.run(self), name="gpt-live-hooks"))
                    if self.audio is not None:
                        workers.append(asyncio.create_task(self._microphone(), name="gpt-live-mic"))
                    self._ready.set_result(None)
                    done, _ = await asyncio.wait([receiver, *workers], return_when=asyncio.FIRST_COMPLETED)
                    if deadline in done:
                        self.stop_reason = "max_duration"
                    for task in done:
                        task.result()
                finally:
                    self.state = "stopping"
                    self.delegations.shutdown()
                    # Stop the devices before waiting for the remote acknowledgement.
                    if self.audio is not None:
                        self.audio.stop()
                    for worker in workers:
                        worker.cancel()
                    results = await asyncio.gather(*workers, return_exceptions=True)
                    for exc in results:
                        if isinstance(exc, Exception):
                            while isinstance(exc, BaseExceptionGroup):
                                exc = exc.exceptions[0]
                            self.last_error = self.last_error or self._safe(f'{type(exc).__name__}: {exc}')
                    # Use a dedicated close-only reader even if the normal
                    # receiver failed on an API error such as decision_failed.
                    if receiver is not None:
                        if not receiver.done():
                            receiver.cancel()
                        results = await asyncio.gather(receiver, return_exceptions=True)
                        if isinstance(results[0], Exception):
                            exc = results[0]
                            self.last_error = self.last_error or self._safe(f'{type(exc).__name__}: {exc}')
                    if started and not self._closed.is_set():
                        try:
                            async with asyncio.timeout(self.config.close_timeout_seconds):
                                await self._send({"type": "session.close", "event_id": str(uuid.uuid4())})
                                await self._receive_close()
                        except Exception as exc:
                            self.close_error = self._safe(f'Session close confirmation: {type(exc).__name__}: {exc}')
                            self.last_error = self.last_error or self.close_error
        except asyncio.CancelledError:
            self.stop_reason = "cancelled"
        except Exception as exc:
            # TaskGroup preserves worker failures as a group; surface the cause.
            while isinstance(exc, BaseExceptionGroup):
                exc = exc.exceptions[0]
            self.last_error = self._safe(f'{type(exc).__name__}: {exc}')
            self.stop_reason = self.stop_reason or ("api_error" if self.last_api_error else "error")
        finally:
            if self.hooks is not None:
                self.hooks.close()
                aclose = getattr(self.hooks, "aclose", None)
                if aclose is not None:
                    try:
                        await aclose()
                    except Exception as exc:
                        self.close_error = self._safe(f'Session cleanup: {type(exc).__name__}: {exc}')
                        self.last_error = self.last_error or self.close_error
            if self._input_pcm:
                try:
                    await asyncio.to_thread(self._save_input_recording)
                except Exception as exc:
                    self.close_error = self._safe(f'Input recording: {type(exc).__name__}: {exc}')
                    self.last_error = self.last_error or self.close_error
                finally:
                    self._input_pcm.clear()
            self._ws = None
            if started and not self.close_confirmed and not self.last_error:
                self.last_error = 'No session close confirmation: final usage was unavailable.'
            self.state = "failed" if self.last_error else "stopped"
            if not self._ready.done():
                self._ready.set_exception(RuntimeError(self.last_error or 'Startup was cancelled.'))
            self._api_key = ""

    async def wait(self) -> None:
        """Wait for the configured duration or an earlier stop or failure."""
        if self._runner is None:
            raise RuntimeError("Start the session first.")
        await asyncio.shield(self._runner)

    async def stop(self) -> dict:
        self.stop_reason = self.stop_reason or "requested"
        self._stop_requested.set()
        self.delegations.shutdown()
        if self._runner is not None:
            await asyncio.shield(self._runner)
        return self.status()

    def status(self) -> dict:
        return {
            "state": self.state, "session_id": self.session_id,
            "sent_audio_bytes": self.sent_audio_bytes,
            "received_audio_bytes": self.received_audio_bytes,
            "close_confirmed": self.close_confirmed, "usage": self.usage,
            "stop_reason": self.stop_reason, "last_error": self.last_error,
            "error_code": (self.last_api_error or {}).get("code"), "close_error": self.close_error,
            "backend_pending": len(self.delegations.pending),
        }

    def recent_events(self, limit: int = 20) -> list[dict]:
        return list(self._events)[-limit:] if limit > 0 else []

    def timeline_snapshot(self) -> dict:
        """Local elapsed time and non-streaming API event names for the UI."""
        return {
            "elapsed_seconds": time.monotonic() - self._started_at,
            "events": [dict(event) for event in self._timeline_events],
        }

    def _save_input_recording(self):
        """Write the sent PCM once the microphone and all check workers have stopped."""
        root = Path(__file__).resolve().parent / "testing" / "audio_checks"
        directory = root / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.input_recording_dir = directory
        with wave.open(str(directory / "input.wav"), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(self.config.sample_rate)
            output.writeframes(self._input_pcm)
        save_checks = getattr(self.hooks, "save_audio_checks", None)
        if save_checks is not None:
            save_checks(directory, self._input_pcm)

    def save_outputs(self, directory: str | Path) -> Path:
        """Explicitly save logs and optional received-audio WAV after stopping.

        WAV concatenates received chunks; it is not a wall-clock conversation
        recording and does not prove which audio reached the physical speaker.
        """
        if self._runner is not None and not self._runner.done():
            raise RuntimeError("Run await session.stop() before saving.")
        directory = Path(directory)
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        report = {
            **self.status(), "input_transcript": self.input_transcript,
            "output_transcript": self.output_transcript,
            "events": list(self._events), "events_truncated": self._event_count > len(self._events),
            "recording_truncated": self.recording_truncated,
        }
        (directory / "session.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if self._output_pcm:
            with wave.open(str(directory / "received_output.wav"), "wb") as audio_file:
                audio_file.setnchannels(1)
                audio_file.setsampwidth(2)
                audio_file.setframerate(self.config.sample_rate)
                audio_file.writeframes(self._output_pcm)
        return directory
