"""Validate the whole selection before making any paid requests."""

import argparse
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from openai import OpenAIError

from vision_harness.runners import IMAGE_COUNTS


def parse_options(folder: Path, cases: tuple[str, ...], *, generation: bool = False):
    parser = argparse.ArgumentParser(
        description="Grade image outputs against a rubric.", allow_abbrev=False
    )
    parser.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="Allow paid image and grading calls.",
    )
    parser.add_argument("--results-dir", type=Path, default=folder / "results")
    parser.add_argument("--run-name", help="A new folder name under --results-dir.")
    parser.add_argument("--model", default="gpt-image-2.6-sunburst")
    parser.add_argument("--judge-model", default="gpt-6.1-terra")
    parser.add_argument("--num-images", type=int, choices=IMAGE_COUNTS, default=1)
    parser.add_argument(
        "--cases",
        default=",".join(cases),
        help=f"Comma-separated selection from {', '.join(cases)}.",
    )
    if generation:
        parser.add_argument("--image-size", default="1024x1536")
        parser.add_argument(
            "--run-ocr",
            action="store_true",
            help="Transcribe the flyer and check the exact copy.",
        )

    args = parser.parse_args()
    selected = [name.strip() for name in args.cases.split(",")]
    if not set(selected) <= set(cases) or len(selected) != len(set(selected)):
        parser.error(f"Choose each case at most once from {', '.join(cases)}.")
    args.cases = selected
    if generation and args.run_ocr and "coffee_flyer_generation" not in selected:
        parser.error("--run-ocr requires coffee_flyer_generation.")
    for model in (args.model, args.judge_model):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]*", model):
            parser.error("Invalid model ID.")
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY in your environment for a live run.")

    name = args.run_name
    if name is None:
        name = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
        parser.error(
            "Use 1 to 80 letters, digits, underscores or hyphens, starting with a letter or digit."
        )
    args.run_dir = args.results_dir / name
    try:
        args.run_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("That run already exists. Choose a new --run-name.")
    return args


def run_cli(main):
    try:
        main()
    except OpenAIError as error:
        raise SystemExit(
            f"{type(error).__name__}: API call failed. Check access, model and quota."
        ) from None
