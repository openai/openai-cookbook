"""Find recurring patterns in 992 synthetic multi-agent traces."""

import argparse
import json
import os
import sys
from pathlib import Path

# Support direct execution when Python's safe path mode omits the script directory.
if sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers.data_prep import load_traces  # noqa: E402
from helpers.macro_eval_pipeline import MODEL, cluster, signatures, summarize  # noqa: E402


def evaluate(live=False, graded=True):
    if live and not os.getenv("OPENAI_API_KEY", "").strip():
        raise SystemExit("Set OPENAI_API_KEY to use paid embeddings.")
    traces, errors = load_traces(graded)
    if live:
        from openai import OpenAI, OpenAIError

        try:
            with OpenAI(timeout=60, max_retries=0) as client:
                labels, tokens = cluster(traces, client)
        except OpenAIError:
            raise SystemExit(
                "Embedding request failed. Check access and available quota."
            ) from None
    else:
        labels, tokens = cluster(traces)
    return {
        "runner_errors": errors,
        "distinct_signatures": len(set(signatures(traces))),
        "method": MODEL if live else "TF-IDF",
        "embedding_tokens": tokens,
        **summarize(traces, labels),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Use paid OpenAI embeddings."
    )
    parser.add_argument(
        "--ungraded",
        action="store_true",
        help="Ignore saved grades and rank by volume.",
    )
    options = parser.parse_args()
    try:
        report = evaluate(options.live, not options.ungraded)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise SystemExit(
            "Cannot verify the analysis. Check the packaged data, saved labels and embedding responses."
        ) from None
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
