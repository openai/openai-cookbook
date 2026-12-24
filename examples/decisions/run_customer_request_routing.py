"""Preview support routing offline. Use --live with OPENAI_API_KEY for paid requests."""

import argparse
import http.client
import json
import os
import sys
from pathlib import Path

# Locate the adjacent helper even when Python safe-path mode is enabled.
example_dir = str(Path(__file__).resolve().parent)
if example_dir not in sys.path:
    sys.path.insert(0, example_dir)

from routing import (  # noqa: E402 - load the helper from this example
    API_URL,
    RoutingError,
    build_request,
    load_demo_messages,
    parse_prediction,
    request_prediction,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--message", help="Use one synthetic message instead of the ten examples."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview", action="store_true", help="Print request bodies offline (default)."
    )
    mode.add_argument(
        "--live", action="store_true", help="Send one billable request per message."
    )
    args = parser.parse_args()
    if args.message is not None and not args.message.strip():
        parser.error("Provide a non-empty message.")
    if args.live and not os.environ.get("OPENAI_API_KEY"):
        parser.error(
            "Set OPENAI_API_KEY or use bash examples/decisions/run_demo.sh --live."
        )

    if args.message is not None:
        cases = [{"id": "custom", "message": args.message}]
    else:
        try:
            cases = load_demo_messages()
        except (OSError, ValueError):
            parser.error("Check customer_requests.json. No requests sent.")

    if args.live:
        print(f"Live routing. Billable requests planned: {len(cases)}.", flush=True)
    else:
        print("Offline preview. No requests sent or predictions made.")

    for index, case in enumerate(cases, start=1):
        print(f"Example {index}/{len(cases)}", flush=True)
        message = case["message"]
        if not args.live:
            print("POST", API_URL)
            print(json.dumps(build_request(message), indent=2))
            continue

        try:
            response, latency_ms = request_prediction(message)
        except RoutingError as exc:
            # The helper supplies a short diagnostic without the response body.
            parser.exit(1, f"Example {index} failed. {exc}\n")
        except (OSError, http.client.HTTPException, RuntimeError, ValueError):
            parser.exit(
                1,
                f"Example {index} failed. Check the connection and response. No retry.\n",
            )

        route, confidence = parse_prediction(response)
        result = {
            "id": case["id"],
            "route": route or "human_review",
            "confidence": confidence,
            "latency_ms": round(latency_ms, 1),
        }
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
