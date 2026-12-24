"""Replay the three listening studies or run one bounded Hindi pronunciation test."""

import argparse
import json
import os
import secrets
import sys
from io import BytesIO
from pathlib import Path

# Isolated Python omits the directory of the script from the import path.
if __name__ == "__main__" and sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import (
    HINDI_PAIR_SCHEMA,
    HINDI_SCHEMA,
    replay_hindi,
    resolve_hindi_comparison,
    schema_for_occurrences,
    transfer_instruction,
    validate_hindi_feedback,
)
from live_audio import assess, live_websocket_client, render_passage, transcribe_reading
from recorded_audio import inspect_pcm, inspect_wav, read_listening_set

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
LIVE_MODEL = "gpt-live-1.2"
EVALUATOR = "gpt-6.3-astra"


def read_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def prompt(name):
    return (HERE / "prompts" / name).read_text(encoding="utf-8").strip()


def replay():
    """Check the bundled files and report saved model judgments without any API calls."""
    hindi = read_fixture("hindi_lakshmi_recorded.json")
    paths = {key: FIXTURES / name for key, name in hindi["recordings"].items()}
    saved = replay_hindi(hindi, paths)
    spanish, readings = read_listening_set(FIXTURES / "spanish_voice_design.json")
    arabic, recordings = read_listening_set(FIXTURES / "arabic_assistant_pair.json")
    # The short clips in the article omit the initial silence from each scored WAV.
    for recording in recordings.values():
        excerpt = recording["listening_excerpt"]
        inspect_wav(FIXTURES / excerpt["file"], excerpt["sha256"])

    print("Saved model judgments. No new listening test or API call.")
    print(
        f"Hindi | {saved['comparison']['outcome']} | {len(paths)} verified recordings"
    )
    for key, path in paths.items():
        print(f"  {key}: {path.name}")
    print(f"Spanish | {len(readings)} verified readings | mean scores across excerpts")
    print(
        "  " + " | ".join(["Criterion", *(clip["label"] for clip in readings.values())])
    )
    for key, label in spanish["dimensions"]:
        row = [label]
        for clip in readings.values():
            scores = [w["review"][key]["score"] for w in clip["windows"]]
            complete = scores and None not in scores
            row.append(f"{sum(scores) / len(scores):.1f}" if complete else "unknown")
        print("  " + " | ".join(row))
    print(
        f"Arabic | {len(recordings)} verified excerpts | one group assessment of the originals"
    )
    for key, score in arabic["assessments"][0]["scores"].items():
        print(f"  {key}: {score}")


class SetupError(ValueError):
    """A fixed, safe message about local prerequisites."""


def live(output):
    """Test one short passage, retry at most once and compare without exposing order."""
    model = os.environ.get("OPENAI_LIVE_MODEL", LIVE_MODEL).strip()
    judge = os.environ.get("OPENAI_AUDIO_EVAL_MODEL", EVALUATOR).strip()
    if not model or not judge or not os.environ.get("OPENAI_API_KEY", "").strip():
        raise SetupError("Set OPENAI_API_KEY and supply nonempty model names.")
    try:
        live_websocket_client()
    except RuntimeError as error:
        raise SetupError(
            "Install websocket-client with python -m pip install -r requirements.txt."
        ) from error
    example = read_fixture("hindi_lakshmi_recorded.json")["example"]
    reference = {
        key: example[key]
        for key in (
            "target_name",
            "target_kind",
            "editorial_devanagari",
            "aliases",
            "reference_status",
            "reference_notes",
        )
    }
    target = reference["target_name"]
    passage = f"कल मेरी मुलाकात {target} से हुई।"
    reference["expected_occurrences"] = 1
    task = json.dumps(reference, ensure_ascii=False)
    rubric = prompt("pronunciation_judge.md")
    comparison = prompt("pronunciation_comparison.md")
    voice = "nira"
    baseline = example["baseline_instructions"]
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = {
        "model": model,
        "evaluator": judge,
        "voice": voice,
        "passage": passage,
        "reference": reference,
        "instructions": baseline,
    }

    def take(name, instructions):
        audio = render_passage(
            passage, voice=voice, instructions=instructions, model=model
        )
        details = inspect_pcm(BytesIO(audio))
        pending = output / f"{name}.tmp"
        pending.write_bytes(audio)
        pending.replace(output / f"{name}.wav")
        transcript = transcribe_reading(
            audio, model=judge, passage=passage, target=target
        )
        feedback = assess(
            [("Recording", audio)],
            instructions=rubric,
            task=task,
            model=judge,
            schema=schema_for_occurrences(HINDI_SCHEMA, 1, target_name=target),
        )
        validate_hindi_feedback(feedback, reference)
        report[name] = {
            "audio": details,
            "transcript": transcript,
            "feedback": feedback,
        }
        return audio, feedback

    first, before = take("before", baseline)
    cue = transfer_instruction(before, reference)
    report["cue"] = cue
    if cue is None:
        report["outcome"] = "no_retry"
    else:
        second, after = take("after", f"{baseline}\n{cue}")
        clips = {"before": first, "after": second}
        order = list(clips)
        secrets.SystemRandom().shuffle(order)
        assignment = dict(zip(("A", "B"), order, strict=True))
        pair = assess(
            [(f"Clip {label}", clips[key]) for label, key in assignment.items()],
            instructions=comparison,
            task=task,
            model=judge,
            schema=schema_for_occurrences(HINDI_PAIR_SCHEMA, 1, target_name=target),
        )
        result = resolve_hindi_comparison(
            before, after, pair, assignment, expected_occurrences=1
        )
        report.update(
            assignment=assignment,
            pair=pair,
            comparison=result,
            outcome=result["outcome"],
        )

    # Only a completed experiment gets a result file. Keep earlier WAVs on failure.
    pending = output / "report.tmp"
    pending.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    pending.replace(output / "report.json")
    print(f"Live Hindi trial | {report['outcome']} | {output / 'report.json'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run one paid trial with at most two readings",
    )
    parser.add_argument("--output", type=Path, help="New directory for live evidence")
    args = parser.parse_args(argv)
    if args.live != (args.output is not None):
        parser.error(
            "Use --live and --output together, or omit both for the offline replay."
        )
    try:
        if args.live:
            live(args.output)
        else:
            replay()
    except SetupError as error:
        parser.exit(1, f"{error}\n")
    except FileExistsError:
        parser.exit(
            1, "Choose a new output directory. Existing evidence was preserved.\n"
        )
    except Exception as error:
        # Do not dump a WebSocket handshake, model output or credentials on failure.
        print(f"Trial stopped ({type(error).__name__}).", file=sys.stderr)
        if args.live:
            parser.exit(
                1,
                "Check setup and model access. Keep partial files and retry in a new directory.\n",
            )
        parser.exit(
            1,
            "Check the bundled recordings and saved evidence against the repository.\n",
        )


if __name__ == "__main__":
    main()
