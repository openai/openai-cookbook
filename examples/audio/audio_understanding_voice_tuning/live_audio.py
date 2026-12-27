"""Run the two cookbook workflows against a caller-selected OpenAI project.

Set OPENAI_API_KEY for voice creation and Live. Audio evaluation uses
OPENAI_PERCEPTIONS_API_KEY if supplied, otherwise OPENAI_API_KEY.
"""

import json
import math
import os
import sys
import time
import wave
from array import array
from base64 import b64decode, b64encode
from contextlib import closing
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from helpers import ptv_request, validate_reading_transcript
from recorded_audio import inspect_pcm

_RATE = 24_000
_BYTES_PER_SECOND = 2 * _RATE
_FRAME_SECONDS = 0.1
_SILENCE_FRAME = b64encode(bytes(int(_BYTES_PER_SECOND * _FRAME_SECONDS))).decode()
_QUIET_SECONDS = 3.5


def _key(for_evaluation=False):
    if for_evaluation and os.environ.get("OPENAI_PERCEPTIONS_API_KEY"):
        return os.environ["OPENAI_PERCEPTIONS_API_KEY"]
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("Set OPENAI_API_KEY for the selected project.")
    return os.environ["OPENAI_API_KEY"]


class _NoRedirect(HTTPRedirectHandler):
    """Never forward an authenticated API request to another URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _post(path, body, key, *, timeout=90):
    request = Request("https://api.openai.com" + path, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
    })
    try:
        with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        error.close()
        request_id = error.headers.get("x-request-id") or "unavailable"
        raise RuntimeError(f"{path} returned HTTP {error.code} (request ID {request_id}).") from None


def create_voice(description: str, *, name: str, script_hint: str | None = None) -> str:
    """Create one saved prompt-generated voice and return its ID."""
    result = _post("/v1/audio/voices", ptv_request(name, description, script_hint), _key())
    voice_id = result.get("id")
    if not isinstance(voice_id, str) or not voice_id.startswith("voice_"):
        raise ValueError("The voice creation response did not contain a saved voice ID.")
    return voice_id


def assess(wavs: list[tuple[str, bytes]], *, instructions: str, task: str,
           model: str, schema: dict | None = None, request_timeout: float = 600) -> str | dict:
    """Evaluate ordered WAVs; allow longer conversations time to return detailed grades."""
    if not isinstance(request_timeout, (int, float)) or not math.isfinite(request_timeout) or request_timeout <= 0:
        raise ValueError("request_timeout must be a positive, finite number of seconds.")
    if not wavs or not all(isinstance(v, str) and v.strip() for v in (instructions, task, model)):
        raise ValueError("Supply WAVs, evaluator instructions, a task and an evaluator model.")
    content = [{"type": "input_text", "text": task}]
    labels = set()
    for label, audio in wavs:
        if not isinstance(label, str) or not label.strip() or label in labels:
            raise ValueError("Give each recording a distinct, nonempty label.")
        labels.add(label)
        inspect_pcm(BytesIO(audio))
        content.extend([{"type": "input_text", "text": label},
                        {"type": "input_audio", "audio_url": "data:audio/wav;base64," + b64encode(audio).decode()}])
    body = {"model": model, "store": False, "instructions": instructions,
            "input": [{"role": "user", "content": content}]}
    if schema is not None:
        body["text"] = {"format": {"type": "json_schema", "name": "speech_assessment",
                                    "strict": True, "schema": schema}}
    response = _post("/v1/responses", body, _key(for_evaluation=True), timeout=request_timeout)
    if response.get("status") != "completed":
        raise RuntimeError(f"Audio evaluation ended with status {response.get('status')!r}.")
    parts = [part for item in response.get("output", []) if item.get("type") == "message"
             for part in item.get("content", [])]
    if any(part.get("type") == "refusal" for part in parts):
        raise RuntimeError("The evaluator declined this assessment.")
    text = "".join(part["text"] for part in parts if part.get("type") == "output_text").strip()
    if not text:
        raise RuntimeError("The evaluator returned no assessment text.")
    if schema is None:
        return text
    result = json.loads(text)
    if not isinstance(result, dict):
        raise ValueError("Expected an assessment JSON object.")
    return result


def transcribe_reading(wav: bytes, *, model: str, passage: str, target: str | None = None) -> str:
    """Blindly transcribe a recording and check its words locally against the passage."""
    transcript = assess(
        [("Recording", wav)], model=model,
        instructions="Transcribe only what you hear, in the spoken language. Mark unclear spans.",
        task="Transcribe this recording.",
    )
    validate_reading_transcript(passage, target, transcript)
    return transcript


def _audible(pcm):
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    # The original experiment uses normalized RMS > 0.006 to detect voiced material.
    return sum(v * v for v in samples) > len(samples) * (32768 * 0.006) ** 2


def _wav(pcm):
    # Use the archive's 20 ms analysis window, retaining 300 ms around the speech.
    window = _BYTES_PER_SECOND // 50
    padding = 3 * _BYTES_PER_SECOND // 10
    voiced = [i for i in range(0, len(pcm), window) if _audible(pcm[i:i + window])]
    if not voiced:
        raise RuntimeError("Live returned no audible speech.")
    audio = pcm[max(0, voiced[0] - padding):voiced[-1] + window + padding]
    output = BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams((1, 2, _RATE, 0, "NONE", "not compressed"))
        writer.writeframes(audio)
    return output.getvalue()


def live_websocket_client():
    """Load the optional client only when a live connection is requested."""
    try:
        import websocket
    except ImportError as error:
        raise RuntimeError(
            "Install websocket-client with uv pip install -r requirements.txt "
            "in the voice tuning directory before a live run."
        ) from error
    if not callable(getattr(websocket, "create_connection", None)) or not hasattr(
        websocket, "WebSocketTimeoutException"
    ):
        raise RuntimeError("Check that websocket-client supplies the websocket module.")
    return websocket


def render_passage(passage: str, *, voice: str, instructions: str, model: str,
                   max_seconds: float = 75) -> bytes:
    """Record one bounded read-aloud Live session as a 24 kHz mono PCM WAV.

    The service streams continuous audio. We wait for instruction acknowledgment,
    audible output and caption, then for quiet audio and transcript inactivity.
    A caller should also check that the speaker completed the intended passage.
    """
    if not isinstance(max_seconds, (int, float)) or not math.isfinite(max_seconds) or max_seconds <= 0:
        raise ValueError("max_seconds must be a positive, finite duration.")
    if not all(isinstance(v, str) and v.strip() for v in (passage, voice, model)):
        raise ValueError("Supply a passage, saved voice ID or stock voice name, and Live model.")
    if not isinstance(instructions, str):
        raise TypeError("Session instructions must be text.")
    websocket = live_websocket_client()
    voice_setting = {"id": voice} if voice.startswith("voice_") else voice
    session = {"model": model, "instructions": instructions, "store": False,
               "audio": {"format": {"type": "audio/pcm", "rate": _RATE}, "output": {"voice": voice_setting}},
               "delegation": {"type": "client"}}
    with closing(websocket.create_connection("wss://api.openai.com/v1/live/sessions", timeout=15,
                 header={"Authorization": f"Bearer {_key()}"}, suppress_origin=True, redirect_limit=0)) as ws:
        ws.send(json.dumps({"type": "session.start", "session": session}))
        return _record(ws, websocket.WebSocketTimeoutException, session, passage, max_seconds=max_seconds)


def _record(ws, timeout_error, session, passage, *, max_seconds=75):
    start = None
    next_frame = 0.0
    deadline = time.monotonic() + max_seconds
    pcm = bytearray()
    last_sound_end = 0
    last_caption = None
    acknowledged = False
    closing_session = False
    while (now := time.monotonic()) < deadline:
        ws.settimeout(3)  # A short read deadline must not constrain writes.
        if start is not None and not closing_session:
            # Live needs real-time input. One frame represents 100 ms of a silent caller.
            if now >= next_frame:
                ws.send(json.dumps({"type": "session.input_audio.append", "audio": _SILENCE_FRAME}))
                next_frame = now + _FRAME_SECONDS
            quiet_pcm = (len(pcm) - last_sound_end) / _BYTES_PER_SECOND
            if (acknowledged and last_sound_end > 0 and last_caption is not None
                    and now - start >= 8 and now - last_caption >= _QUIET_SECONDS
                    and quiet_pcm >= _QUIET_SECONDS):
                ws.send(json.dumps({"type": "session.close"}))
                closing_session = True
                deadline = min(deadline, now + 15)
        # Wake for the next scheduled input frame even if no server event arrives.
        wait = _FRAME_SECONDS
        if start is not None and not closing_session:
            wait = max(0.001, min(wait, next_frame - time.monotonic()))
        ws.settimeout(wait)
        try:
            raw = ws.recv()
        except timeout_error:
            continue
        if not raw:
            raise RuntimeError("Live disconnected before acknowledging session.close.")
        event = json.loads(raw)
        kind = event["type"]
        if kind == "error":
            raise RuntimeError(f"Live rejected an event ({event.get('error', {}).get('code', 'unknown')}).")
        if kind == "session.started":
            effective = event["session"]
            if start is not None or any(effective.get(k) != session[k] for k in ("model", "instructions")):
                raise RuntimeError("Live did not acknowledge the requested session settings.")
            if (effective["audio"]["output"]["voice"] != session["audio"]["output"]["voice"]
                    or effective["audio"]["format"] != session["audio"]["format"]):
                raise RuntimeError("Live acknowledged a different voice or audio format.")
            start = now
            ws.send(json.dumps({"type": "session.instructions.append", "event_id": "read-sentence",
                                "delegation_id": None, "content": "Read aloud: " + passage}))
        elif kind == "session.instructions.appended" and event.get("client_event_id") == "read-sentence":
            acknowledged = True
        elif kind == "session.output_transcript.delta" and event.get("delta", "").strip():
            if closing_session:
                raise RuntimeError("Speech continued during finalization. Discard this take.")
            last_caption = now
        elif kind == "session.output_audio.delta":
            chunk = b64decode(event["delta"], validate=True)
            if _audible(chunk):
                if closing_session:
                    raise RuntimeError("Speech continued during finalization. Discard this take.")
                last_sound_end = len(pcm) + len(chunk)
            pcm.extend(chunk)
        elif kind == "session.closed":
            if not closing_session or event.get("reason") != "close_requested":
                raise RuntimeError("Live closed before the requested reading finished.")
            return _wav(pcm)
    raise TimeoutError("Live timed out before the full reading and session close were confirmed.")
