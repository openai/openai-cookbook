"""Compare four transcription paths on the same public, single-turn recording."""

import argparse
import asyncio
import base64
import hashlib
import io
import json
import os
import wave
from pathlib import Path

from openai import AsyncOpenAI

RECORDING = (
    Path(__file__).resolve().parents[1]
    / "duplex_voice_agent_evaluation/walk_harness/data/audio/conditioned/restaurant_001_clean.wav"
)
RECORDING_SHA256 = "7d28a1ce1d83c67b9ce0d3dbb42ef3034d899d358308e53f0b10886f509599c1"
FILE_MODEL = "gpt-transcribe"
LIVE_MODEL = "gpt-live-transcribe"
HINTS = {
    "prompt": "A customer making a restaurant reservation.",
    "keywords": ["Maya"],
    "languages": ["en"],
}
RATE = 24_000
CHUNK_BYTES = RATE * 2 // 10  # 100 ms of mono PCM16


def read_recording() -> tuple[bytes, bytes]:
    # Send only the reviewed public clip, even if the path changes locally.
    recording = RECORDING.read_bytes()
    if hashlib.sha256(recording).hexdigest() != RECORDING_SHA256:
        raise ValueError("The public recording changed. Restore the original WAV.")
    with wave.open(io.BytesIO(recording)) as source:
        if (source.getframerate(), source.getsampwidth(), source.getnchannels()) != (
            RATE,
            2,
            1,
        ):
            raise ValueError("Expected 24 kHz mono PCM16 audio.")
        return recording, source.readframes(source.getnframes())


def result(text, event, deltas=0):
    if not text or not text.strip():
        raise ValueError("Expected a nonempty final transcript for this clip.")
    languages = getattr(event, "languages", None)
    return {
        "text": text.strip(),
        "languages": None
        if languages is None
        else [language.code for language in languages],
        "deltas": deltas,
    }


async def transcribe_file(client, wav, *, stream):
    response = await client.audio.transcriptions.create(
        model=FILE_MODEL,
        file=("reservation.wav", wav, "audio/wav"),
        response_format="json",
        stream=stream,
        **HINTS,
    )
    if not stream:
        return result(response.text, response)

    deltas = 0
    async with response:
        async for event in response:
            if event.type == "transcript.text.delta":
                deltas += 1
            elif event.type == "transcript.text.done":
                return result(event.text, event, deltas)
            elif event.type == "error":
                raise RuntimeError("File transcription failed.")
    raise RuntimeError("File stream ended before the final transcript.")


async def send_turn(connection, pcm, *, paced):
    for offset in range(0, len(pcm), CHUNK_BYTES):
        chunk = pcm[offset : offset + CHUNK_BYTES]
        await connection.input_audio_buffer.append(
            audio=base64.b64encode(chunk).decode("ascii")
        )
        if paced:
            await asyncio.sleep(len(chunk) / (2 * RATE))
    await connection.input_audio_buffer.commit()


async def receive_event(connection):
    event = await connection.recv()
    if event.type in ("error", "conversation.item.input_audio_transcription.failed"):
        raise RuntimeError("Realtime transcription failed.")
    return event


async def receive_turn(connection):
    # A live delta can arrive before the server acknowledges the commit.
    deltas = {}
    committed_id = None
    while True:
        event = await receive_event(connection)
        if event.type == "input_audio_buffer.committed":
            committed_id = event.item_id
        elif event.type == "conversation.item.input_audio_transcription.delta":
            deltas[event.item_id] = deltas.get(event.item_id, 0) + 1
        elif event.type == "conversation.item.input_audio_transcription.completed":
            if committed_id and event.item_id == committed_id:
                return result(event.transcript, event, deltas.get(committed_id, 0))


async def transcribe_turn(client, pcm, *, model):
    live = model == LIVE_MODEL
    transcription = {"model": model, **HINTS}
    if live:
        transcription["delay"] = "low"
    session = {
        "type": "transcription",
        "audio": {
            "input": {
                "format": {"type": "audio/pcm", "rate": RATE},
                "turn_detection": None,
                "transcription": transcription,
            }
        },
    }

    async with client.realtime.connect(
        extra_query={"intent": "transcription"}
    ) as connection:
        await connection.session.update(session=session)
        while True:
            event = await receive_event(connection)
            if event.type == "session.updated":
                if event.session.audio.input.transcription.model != model:
                    raise RuntimeError("Unexpected transcription model.")
                break
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(send_turn(connection, pcm, paced=live))
            final = tasks.create_task(receive_turn(connection))
        return final.result()


async def run(wav, pcm):
    # Bound the entire demo, including waiting for missing final events.
    async with asyncio.timeout(90), AsyncOpenAI(max_retries=0) as client:
        return {
            "file": await transcribe_file(client, wav, stream=False),
            "streamed_file": await transcribe_file(client, wav, stream=True),
            "live": await transcribe_turn(client, pcm, model=LIVE_MODEL),
            "committed_turn": await transcribe_turn(client, pcm, model=FILE_MODEL),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Send the public clip for four paid transcriptions.",
    )
    args = parser.parse_args()
    wav, pcm = read_recording()
    if not args.live:
        print("Public WAV verified. Use --live for four paid transcriptions.")
        return
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY before running with --live.")
    try:
        transcripts = asyncio.run(run(wav, pcm))
    except TimeoutError:
        raise SystemExit(
            "Transcription timed out before all four results arrived."
        ) from None
    except Exception as error:
        raise SystemExit(
            f"{type(error).__name__}: could not complete transcription. Check API access and WebSocket connectivity."
        ) from None
    print(json.dumps(transcripts, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
