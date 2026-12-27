"""Run the interview using a microphone or a caller's paced WAV recording."""

import argparse
import asyncio
from contextlib import closing
import json
import math
from pathlib import Path
import signal
import sqlite3
import sys

from voice.config import api_key
from voice.audio import MicrophoneAudio, WavAudio
from .live import prepare_interview, require_aiohttp, run_interview
from .store import ATS, InvalidInterview


async def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--mic", action="store_true")
    source.add_argument("--input-wav", type=Path)
    source.add_argument(
        "--describe",
        action="store_true",
        help="Print the exact Live session.start without connecting",
    )
    parser.add_argument("--output", type=Path, default=Path("runs/interview"))
    parser.add_argument("--duration", type=float, default=120, help="Conversation time in seconds")
    parser.add_argument("--database", type=Path, help="Resume an interview from this SQLite file")
    parser.add_argument("--voice", default="marin")
    args = parser.parse_args()
    if args.describe:
        # Build the example in memory so --describe leaves the caller's database alone.
        with closing(ATS()) as store:
            if args.database is not None:
                try:
                    store.load_for_description(args.database)
                except (OSError, sqlite3.Error, InvalidInterview) as exc:
                    code = getattr(exc, "sqlite_errorcode", None)
                    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                        parser.error("The --database file is locked. Please try again later.")
                    parser.error(
                        "Could not read --database. "
                        "Choose an existing SQLite interview created by this example."
                    )
            payload, _ = prepare_interview(
                store, "describe", lambda *a, **kw: None, voice=args.voice
            )
            print(json.dumps(payload, indent=2))
        return 0
    if not math.isfinite(args.duration) or args.duration <= 0:
        parser.error("Choose a positive duration")
    key = api_key()
    # Opening a saved interview can create tables, so check the transport first.
    try:
        require_aiohttp()
    except ModuleNotFoundError as exc:
        if exc.name != "aiohttp":
            raise
        parser.error(
            "Live interviews require aiohttp. Run 'uv sync --locked' in the example directory."
        )
    source = MicrophoneAudio() if args.mic else WavAudio(args.input_wav)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    store = ATS(args.database) if args.database else None
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        result = await run_interview(
            source,
            args.output,
            api_key=key,
            duration=args.duration,
            voice=args.voice,
            stop=stop,
            store=store,
        )
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)
        if store:
            store.close()
    print(json.dumps(result, indent=2))
    return int(result["status"] != "collected")


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except (OSError, ValueError) as exc:
        print(
            f"Interview could not start ({type(exc).__name__}). Check the input, configuration, and output path.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
