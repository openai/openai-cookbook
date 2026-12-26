"""Generate walk-harness audio assets from the crawl CSV.

Requires ffmpeg: `brew install ffmpeg`
"""

import argparse
import asyncio
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from openai import AsyncOpenAI

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from crawl_harness.run_realtime_evals import load_dataset
from shared.realtime_harness_utils import DEFAULT_REALTIME_MODEL, synthesize_caller
from walk_harness.run_realtime_evals import read_ulaw_wav

DEFAULT_SOURCE_CSV = (
    ROOT_DIR / "crawl_harness" / "data" / "customer_service_synthetic.csv"
)
DEFAULT_OUTPUT_DIR = ROOT_DIR / ".generated" / "audio"
DEFAULT_OUTPUT_CSV = ROOT_DIR / ".generated" / "replay.csv"

DEFAULT_TTS_MODEL = DEFAULT_REALTIME_MODEL
DEFAULT_VOICE = "alloy"
DEFAULT_TTS_SAMPLE_RATE_HZ = 24000
DEFAULT_TARGET_SAMPLE_RATE_HZ = 8000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Generate G.711 mu-law WAV files for the walk harness. Requires ffmpeg: `brew install ffmpeg`.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="Allow paid API calls. Use only synthetic or authorized inputs.",
    )
    parser.add_argument("--source-csv", type=Path, default=DEFAULT_SOURCE_CSV)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--output-csv", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument(
        "--caller-model",
        "--tts-model",
        dest="tts_model",
        default=DEFAULT_TTS_MODEL,
        help="Realtime model that reads each scripted caller line.",
    )
    parser.add_argument("--voice", type=str, default=DEFAULT_VOICE)
    parser.add_argument(
        "--tts-sample-rate-hz",
        type=int,
        choices=[DEFAULT_TTS_SAMPLE_RATE_HZ],
        default=DEFAULT_TTS_SAMPLE_RATE_HZ,
    )
    parser.add_argument(
        "--target-sample-rate-hz",
        type=int,
        choices=[DEFAULT_TARGET_SAMPLE_RATE_HZ],
        default=DEFAULT_TARGET_SAMPLE_RATE_HZ,
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Regenerate audio even if output exists.",
    )
    return parser.parse_args()


def encode_pcm_to_ulaw_wav(
    pcm: bytes,
    output_wav_path: Path,
    input_sample_rate_hz: int,
    target_sample_rate_hz: int,
) -> None:
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(input_sample_rate_hz),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-ar",
        str(target_sample_rate_hz),
        "-ac",
        "1",
        "-c:a",
        "pcm_mulaw",
        str(output_wav_path),
    ]
    subprocess.run(command, input=pcm, check=True, timeout=30)


async def generate(args: argparse.Namespace) -> None:
    dataset = load_dataset(args.source_csv)
    output_dir = args.output_dir.resolve()
    manifest = args.output_csv
    if (
        manifest.suffix.lower() != ".csv"
        or manifest.resolve() == args.source_csv.resolve()
    ):
        raise ValueError("Use a separate .csv file for replay.")
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("Install FFmpeg before generating phone audio.")
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    # Stage and publish in the same physical directory, even after a symlink and "..".
    # Keep the filename intact so the checks below still reject symlink targets.
    manifest = manifest.parent.resolve() / manifest.name
    relative_dir = output_dir.relative_to(manifest.parent, walk_up=True)
    names = [f"{case}.wav" for case in dataset["example_id"]]
    for target in [manifest, *(output_dir / name for name in names)]:
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError("Choose a regular output file without links.")
        if target.exists() and not args.overwrite:
            raise FileExistsError(
                "Use fresh output paths or --overwrite to regenerate the set."
            )

    # Finish every paid call and validate the entire set before replacing a recording.
    # Stage each output on its own volume.
    with (
        tempfile.TemporaryDirectory(dir=output_dir) as staging,
        tempfile.TemporaryDirectory(dir=manifest.parent) as csv_staging,
    ):
        replay = dataset.drop(columns=["expected_keywords"], errors="ignore")
        replay["audio_path"] = [(relative_dir / name).as_posix() for name in names]
        staged_manifest = Path(csv_staging) / "replay.csv"
        replay.to_csv(staged_manifest, index=False)

        async with AsyncOpenAI() as client:
            for name, text in zip(names, dataset["user_text"], strict=True):
                pcm = await synthesize_caller(client, text, args.tts_model, args.voice)
                wav = Path(staging) / name
                encode_pcm_to_ulaw_wav(
                    pcm, wav, args.tts_sample_rate_hz, args.target_sample_rate_hz
                )
                read_ulaw_wav(wav, args.target_sample_rate_hz)

        for name in names:
            (Path(staging) / name).replace(output_dir / name)
        staged_manifest.replace(manifest)
    print(f"Wrote {len(names)} recordings and {args.output_csv}")


def main() -> None:
    asyncio.run(generate(parse_args()))


if __name__ == "__main__":
    main()
