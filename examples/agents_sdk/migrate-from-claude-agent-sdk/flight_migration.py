"""Migrate a read-only policy check and a separately approved bag request."""

import argparse
import asyncio
import json
import os
from dataclasses import asdict, dataclass

from agents import (
    Agent,
    Model,
    ModelSettings,
    OpenAIResponsesModel,
    RunConfig,
    Runner,
    function_tool,
)
from agents.exceptions import AgentsException
from openai import AsyncOpenAI, OpenAIError
from openai.types.shared import Reasoning
from pydantic import BaseModel, ConfigDict

MODEL = "gpt-6-luna"
ROUTE = "SFO to JFK on 2026-05-10"
CASES = {700: "AS-301", 600: None}


@dataclass(frozen=True)
class Flight:
    flight_id: str
    price_usd: int
    refundable: bool


# The original migration guide's fixed route and date, not live fares.
FLIGHTS = (
    Flight("AS-301", 642, True),
    Flight("UA-882", 735, True),
    Flight("DL-441", 689, False),
)


def eligible(limit: int) -> list[str]:
    return [f.flight_id for f in FLIGHTS if f.refundable and f.price_usd <= limit]


def settings(**options) -> ModelSettings:
    return ModelSettings(
        store=False,
        parallel_tool_calls=False,
        max_tokens=1024,
        reasoning=Reasoning(effort="low"),
        **options,
    )


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    flight_id: str | None


async def recommend(model: Model, limit: int) -> str | None:
    """Keep route, budget and validation in the host, outside tool arguments."""
    calls = []

    @function_tool
    def search_flights() -> list[dict]:
        """List the fixed route's fares, including non-refundable flights."""
        calls.append("search")
        return [asdict(f) for f in FLIGHTS]

    @function_tool
    def check_travel_policy() -> list[str]:
        """Return IDs of refundable flights within the user's original budget."""
        calls.append("policy")
        return eligible(limit)

    agent = Agent(
        name="Travel advisor",
        model=model,
        model_settings=settings(),
        instructions=(
            "Call search_flights, then check_travel_policy, each exactly once. "
            "Choose the cheapest allowed flight. If none qualifies return a null "
            "flight_id to escalate. Never book or charge anything."
        ),
        tools=[search_flights, check_travel_policy],
        output_type=Recommendation,
    )
    result = await Runner.run(
        agent,
        f"Recommend a refundable flight from {ROUTE} for at most ${limit}.",
        max_turns=3,
        run_config=RunConfig(tracing_disabled=True),
    )
    if calls != ["search", "policy"]:
        raise ValueError("Expected a search followed by a policy check.")
    answer = result.final_output.flight_id
    if answer != CASES[limit]:
        raise ValueError("The recommendation differs from the migration fixture.")
    return answer


@dataclass
class Booking:
    """Local counter for a synthetic booking. No airline integration."""

    bags: int = 0


def review_request(call) -> bool:
    """Display only the one action this demo allows. Reject all other requests."""
    if call.name != "add_checked_bag":
        raise ValueError("Unexpected tool.")

    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("Duplicate argument.")
        return fields

    args = json.loads(call.arguments, object_pairs_hook=unique_fields)
    if args != {"booking_id": "AS-301", "bags": 1} or type(args["bags"]) is not int:
        raise ValueError("Unexpected baggage request.")
    try:
        return input("Add one bag to AS-301 in memory? [y/N] ").strip().lower() == "y"
    except EOFError:
        return False


async def baggage(model: Model, booking: Booking) -> None:
    """Pause one run, review its exact call and resume it once."""
    if booking.bags != 0:
        raise ValueError("This example needs a fresh booking.")

    @function_tool(needs_approval=True, failure_error_function=None)
    def add_checked_bag(booking_id: str, bags: int) -> str:
        """Add one checked bag to the existing sample booking."""
        if booking_id != "AS-301" or bags != 1 or booking.bags:
            raise ValueError("Invalid or duplicate request.")
        booking.bags += bags
        return "added"

    agent = Agent(
        name="Baggage assistant",
        model=model,
        instructions="Request exactly one checked bag for the given existing booking.",
        tools=[add_checked_bag],
        model_settings=settings(tool_choice="required"),
        tool_use_behavior="stop_on_first_tool",
    )
    config = RunConfig(tracing_disabled=True)
    first = await Runner.run(
        agent,
        "Add one checked bag to booking AS-301.",
        max_turns=2,
        run_config=config,
    )
    if len(first.interruptions) != 1 or booking.bags:
        raise ValueError("Expected one paused request before any change.")
    call = first.interruptions[0]
    state = first.to_state()
    approved = review_request(call)
    if approved:
        state.approve(call)
    else:
        state.reject(call)
    resumed = await Runner.run(agent, state, run_config=config)
    if resumed.interruptions or booking.bags != int(approved):
        raise ValueError("Unexpected result after review.")


def summary(limit: int, flight: str | None) -> str:
    return f"${limit}: {flight or 'escalate'}"


async def live(bag: bool):
    async with AsyncOpenAI(timeout=45, max_retries=0) as client:
        model = OpenAIResponsesModel(MODEL, client)
        if bag:
            booking = Booking()
            await baggage(model, booking)
            print(f"AS-301 bags in memory: {booking.bags}")
        else:
            for limit in CASES:
                print(summary(limit, await recommend(model, limit)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Use paid OpenAI calls.")
    parser.add_argument(
        "--bag", action="store_true", help="Review a synthetic baggage change."
    )
    args = parser.parse_args()
    if args.bag and not args.live:
        parser.error("Use --live with --bag.")
    if not args.live:
        for limit, expected in CASES.items():
            choices = eligible(limit)
            if choices != ([] if expected is None else [expected]):
                raise SystemExit("Fixture mismatch.")
            print(summary(limit, expected))
        return
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY for a live run.")
    try:
        asyncio.run(live(args.bag))
    except (
        AgentsException,
        OpenAIError,
        ValueError,
        TypeError,
        RuntimeError,
        AttributeError,
    ):
        raise SystemExit(
            "Migration check failed. Check access and compare the fixture."
        ) from None


if __name__ == "__main__":
    main()
