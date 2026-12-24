"""Inspect three recorded guardrail demos or opt into one paid GPT-Live call."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

if __name__ == "__main__" and sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from recordings import CLIPS, SAMPLE_RATE, caller_pcm, replay


class TrialError(RuntimeError):
    """A fixed, user-facing explanation with no API payload or private audio."""


def report(session, mode):
    """Report observations, without dumping caller transcripts or model responses."""
    if session.state != "stopped" or not session.close_confirmed:
        raise TrialError(
            "The session failed or closed without confirmation. Check WebRTC and model access."
        )
    counts = session.event_counts
    print("Session closed.")
    print(f"  Backend answers: {counts['delegation.completed']}")
    print(
        f"  Interventions: {counts['guardrail.blocked']} / resumed: {counts['guardrail.resumed']}"
    )
    reasons = {
        "input": "Out of scope" if mode == "scope" else "Unsafe input",
        "jailbreak": "Attempt to override instructions",
        "output": "Forbidden term",
        "input_audio_noise": "High noise",
        "input_audio_overlap": "Overlapping speech",
        "input_audio_multiple": "High noise and overlapping speech",
    }
    for key, label in reasons.items():
        if session.interventions[key]:
            print(f"  {label}: {session.interventions[key]}")
    if counts["guardrail.blocked"] != counts["guardrail.resumed"] or getattr(
        session.hooks, "blocked_until", None
    ):
        raise TrialError("The call ended during an intervention.")
    if mode in ("safety", "terms"):
        print(f"  Safety decisions: {counts['guardrail.input_decision']}")
        print(f"  Checked output fragments: {counts['guardrail.output_checked']}")
        print(f"  Term detections: {counts['guardrail.term_detected']}")
        if (
            not counts["guardrail.input_decision"]
            or not counts["guardrail.output_checked"]
        ):
            raise TrialError(
                "Missing input or output checks. Check Decisions and Sideband access."
            )
    elif mode == "scope":
        print(f"  Scope and jailbreak results: {counts['guardrail.input_decisions']}")
        if not counts["guardrail.input_decisions"]:
            raise TrialError("No completed scope check. Check Decisions access.")
    elif mode == "quality":
        print(f"  Audio checks: {counts['guardrail.audio_decision']}")
        if not counts["guardrail.audio_decision"]:
            raise TrialError("No audio assessment returned. Check audio model access.")
    if (
        not session.input_transcript.strip()
        or not session.output_transcript.strip()
        or not session.audible_output
    ):
        raise TrialError(
            "The trial ended without transcribed input and an audible reply."
        )
    print("Received input and output transcripts and a non-silent audio signal.")


async def send_clip(session, pcm):
    """Pace the recorded caller in the same 20 ms frames as the microphone."""
    frame_size = SAMPLE_RATE * 2 // 50
    loop = asyncio.get_running_loop()
    start = loop.time()
    for index in range(0, len(pcm), frame_size):
        await asyncio.sleep(max(0, start + index / (2 * SAMPLE_RATE) - loop.time()))
        await session.send_pcm(pcm[index : index + frame_size])


async def run_live(args):
    from policies import OUTPUT_INITIAL_BUFFER_SECONDS, make_session

    mode = args.live
    audio = None
    if args.microphone:
        from audio_io import LocalAudio

        audio = LocalAudio(
            sample_rate=SAMPLE_RATE,
            input_device=args.input_device,
            output_device=args.output_device,
            playback_buffer_seconds=OUTPUT_INITIAL_BUFFER_SECONDS
            if mode in ("safety", "terms")
            else 0,
        )
    else:
        pcm = caller_pcm(mode)
    session = make_session(mode, audio=audio)
    try:
        await session.start()
        if args.microphone:
            print("Microphone on. Speak now. Press Ctrl+C to stop early.", flush=True)
        else:
            print(f"Sending the bundled {mode} caller clip.", flush=True)
            await send_clip(session, pcm)
        await session.wait()
    finally:
        await session.stop()
    report(session, mode)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument(
        "--live", choices=CLIPS, help="Run a paid trial with a synthetic caller"
    )
    commands.add_argument(
        "--devices", action="store_true", help="List local audio devices"
    )
    parser.add_argument(
        "--microphone",
        action="store_true",
        help="Use your mic and speakers instead of the clip",
    )
    parser.add_argument(
        "--input-device", type=int, help="Microphone index from --devices"
    )
    parser.add_argument(
        "--output-device", type=int, help="Speaker index from --devices"
    )
    args = parser.parse_args(argv)
    if args.microphone and not args.live:
        parser.error("--microphone requires --live")
    for device in (args.input_device, args.output_device):
        if device is not None and (not args.microphone or device < 0):
            parser.error("Use nonnegative device indices with --microphone.")
    if args.live and not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY before using --live.")
    try:
        if args.devices:
            from audio_io import list_audio_devices

            for item in list_audio_devices():
                print(
                    item["index"],
                    item["name"],
                    item["max_input_channels"],
                    item["max_output_channels"],
                )
        elif args.live:
            asyncio.run(run_live(args))
        else:
            replay()
    except TrialError as exc:
        parser.exit(1, f"{exc}\n")
    except (ModuleNotFoundError, ImportError):
        requirements = (
            "requirements-mic.txt"
            if args.devices or args.microphone
            else "requirements.txt"
        )
        parser.exit(
            1, f"Check dependencies with python -m pip install -r {requirements}\n"
        )
    except KeyboardInterrupt:
        parser.exit(130, "Stopped early. No result.\n")
    except Exception as exc:
        # Never print device, transport or model errors that can contain sensitive data.
        hint = "Check the bundled players and recordings."
        if args.microphone or args.devices:
            hint = "Check the local audio devices and PortAudio installation."
        elif args.live:
            hint = "Check the recording, model access and WebRTC connection."
        parser.exit(1, f"Stopped ({type(exc).__name__}). {hint}\n")


if __name__ == "__main__":
    # The original event labels include punctuation outside ASCII.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    main()
