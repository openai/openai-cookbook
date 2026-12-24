"""Compare support quality and measured usage. Only --live makes requests."""

import argparse
import json
import sys
from pathlib import Path

from openai import OpenAI, OpenAIError

# Use the helpers beside this script even under Python's safe-path mode.
if __name__ == "__main__" and sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluation import Trial, summarize  # noqa: E402
from live_api import compare_ticket  # noqa: E402
from support import HERE, fixtures  # noqa: E402


def run(out: Path, live: bool):
    tickets, expected = fixtures()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    trials = []
    if live:
        with (
            OpenAI(timeout=90, max_retries=0) as client,
            (out / "measurements.jsonl").open("x", encoding="utf-8") as measurements,
            (out / "qa.jsonl").open("x", encoding="utf-8") as batch,
            (out / "reviews.jsonl").open("x", encoding="utf-8") as reviews,
        ):
            for i, ticket in enumerate(tickets):
                trial, row, evidence = compare_ticket(client, ticket, i)
                print(trial.model_dump_json(), file=measurements, flush=True)
                print(json.dumps(row), file=batch, flush=True)
                print(json.dumps(evidence), file=reviews, flush=True)
                trials.append(trial)
                print(f"Reviewed {ticket.ticket_id}", file=sys.stderr, flush=True)
    else:
        for line in (
            (HERE / "measurements.jsonl").read_text(encoding="utf-8").splitlines()
        ):
            trials.append(Trial.model_validate_json(line))

    report = {
        "mode": "live" if live else "replay",
        **summarize(tickets, expected, trials),
    }
    with (out / "summary.json").open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Run a paid ten-ticket comparison."
    )
    parser.add_argument(
        "--out", required=True, type=Path, help="New, private output directory."
    )
    args = parser.parse_args()
    try:
        summary = run(args.out, args.live)
    except FileExistsError:
        parser.error("Choose a fresh output directory for this run.")
    except OpenAIError:
        parser.error(
            "Request failed. Check credentials, model access and limits. Prior requests may have incurred charges."
        )
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        parser.error(
            "Check fixtures, responses, usage details and output path. Discard incomplete comparisons."
        )
    print(json.dumps(summary, indent=2))
