"""Prepare one SchemaFlow review bundle. This program never opens a database."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

if sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from agents.exceptions import AgentsException  # noqa: E402
from openai import OpenAIError  # noqa: E402

from contract import CHANGE, IMPACT, PLAN, write_bundle  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="A new directory under an existing trusted directory.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Upload the sample PDF and use paid API calls.",
    )
    args = parser.parse_args()
    if args.out.exists() or args.out.is_symlink() or not args.out.parent.is_dir():
        parser.error("Use a new output directory under an existing directory.")
    if args.live and not os.getenv("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY for the paid run.")
    try:
        if args.live:
            from live import run_live

            proposal = asyncio.run(run_live())
        else:
            proposal = (CHANGE, IMPACT, PLAN, [])
        write_bundle(args.out, *proposal)
    except (
        AgentsException,
        OpenAIError,
        ValueError,
        RuntimeError,
        OSError,
        TypeError,
        AttributeError,
    ):
        raise SystemExit(
            "Review incomplete. Check the output directory, model access and mapping. "
            "After a failed live run check your project's files and vector stores for leftover resources."
        ) from None
    print("Prepared review.json and review.sql. No database connected.")


if __name__ == "__main__":
    main()
