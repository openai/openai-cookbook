"""Search synthetic flights, then check the selected flight with the runtime tools."""

import argparse
import json
import os
import shutil
import urllib.request
from pathlib import Path

from agent import run_deterministic
from demo_date import demo_travel_date
from flight_helpers import (
    live_runtime_environment,
    local_runtime_service,
    run,
    run_agent_evaluation,
)
from schemas import RuntimeRequest

RUNTIME_DIR = Path(__file__).resolve().parent
MCP_DIR = RUNTIME_DIR.parent / "mcp-adapter"


def check_flight(date):
    search = RuntimeRequest(
        action="search_flights", origin="DAL", destination="MDW", travel_date=date
    )
    result = run_deterministic(search, execution_mode="local").model_dump(
        mode="json", by_alias=True
    )
    flights = result["data"]["flights"]
    if not flights or any(f["travelDate"] != date for f in flights):
        raise ValueError("No matching flights for the demo date")
    first = flights[0]
    status = RuntimeRequest(
        action="get_live_status",
        flight_number=first["flightNumber"],
        origin=first["origin"],
        travel_date=date,
    )
    answer = run_deterministic(status, execution_mode="local").model_dump(
        mode="json", by_alias=True
    )
    if (
        answer["data"]["flight"]["flightNumber"] != first["flightNumber"]
        or answer["data"]["flight"]["travelDate"] != date
    ):
        raise ValueError("Status belongs to another flight")
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--http", action="store_true", help="Check the local runtime HTTP interface."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Invoke the configured AWS runtime via the built Node adapter.",
    )
    parser.add_argument("--evaluate", action="store_true", help="Run a paid Promptfoo evaluation.")
    args = parser.parse_args()
    date = demo_travel_date()
    result = check_flight(date)
    print(json.dumps(result, indent=2))
    if args.http:
        flight = result["data"]["flight"]
        query = {
            "action": "get_live_status",
            "origin": "DAL",
            "flight_number": flight["flightNumber"],
            "travel_date": date,
        }
        with local_runtime_service(RUNTIME_DIR) as (base_url, health):
            request = urllib.request.Request(
                f"{base_url}/invocations",
                data=json.dumps(query).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                reply = json.loads(response.read())
            if (
                health["status"] != "Healthy"
                or reply["data"]["flight"] != flight
                or reply["executionMode"] != "deployed"
            ):
                raise RuntimeError("Runtime health or flight status mismatch")
            print("Local HTTP check passed.")

    if not (args.live or args.evaluate):
        return
    node = shutil.which("node")
    if not node:
        parser.error("Install Node.js first.")
    if args.evaluate:
        print(json.dumps(run_agent_evaluation(node, RUNTIME_DIR), indent=2))
    if args.live:
        if not os.getenv("AGENTCORE_RUNTIME_AGENT_ARN", "").strip():
            raise RuntimeError("Set AGENTCORE_RUNTIME_AGENT_ARN before enabling --live.")
        live_env = live_runtime_environment(date)
        # Call the built runner directly to keep unrelated .env credentials out.
        live = run([node, "dist/live-smoke.js"], MCP_DIR, live_env, timeout_seconds=300)
        live_result = json.loads(live.stdout.strip().splitlines()[-1])
        if (
            live_result["provider"] != "agentcore-runtime"
            or live_result["executionMode"] != "deployed"
            or live_result["action"] != "get_live_status"
            or live_result["flight"]["flightNumber"] != result["data"]["flight"]["flightNumber"]
            or live_result["flight"]["travelDate"] != date
        ):
            raise RuntimeError("Live response did not match the selected demo flight.")
        print(json.dumps(live_result, indent=2))


if __name__ == "__main__":
    main()
