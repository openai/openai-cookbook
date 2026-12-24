"""Keep confirmed travel preferences between trips in one Python process."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import dataclass, field
from typing import Literal

from agents import Agent, Model, ModelSettings, RunConfig, Runner
from pydantic import BaseModel

MODEL = "gpt-6.1-terra"


class Preferences(BaseModel, frozen=True, extra="forbid"):
    seat: Literal["aisle", "window"] | None = None
    meal: Literal["standard", "vegetarian"] | None = None

    def with_updates(self, choices: Preferences) -> Preferences:
        """An unspecified choice keeps the previous value."""
        return Preferences(
            seat=choices.seat or self.seat,
            meal=choices.meal or self.meal,
        )


@dataclass
class Traveler:
    """The application owns one profile per traveler. Only the app can edit it."""

    saved: Preferences = field(default_factory=Preferences)

    def remember(self, confirmed: Preferences) -> None:
        self.saved = self.saved.with_updates(confirmed)

    def forget(self) -> None:
        self.saved = Preferences()


@dataclass
class Trip:
    traveler: Traveler
    overrides: Preferences = field(default_factory=Preferences)

    async def suggest(self, request: str, *, model: str | Model = MODEL) -> Preferences:
        defaults = self.traveler.saved.with_updates(self.overrides)
        agent = Agent(
            name="Travel concierge",
            model=model,
            model_settings=ModelSettings(store=False),
            instructions=(
                "Suggest a seat and meal. Use the traveler's explicit choices in "
                "the current request first, then the supplied defaults. Return null "
                "for an unspecified choice. Do not infer preferences from the destination."
            ),
            output_type=Preferences,
        )
        # Send only this trip's effective choices. Never put user text in instructions.
        result = await Runner.run(
            agent,
            input=json.dumps({"defaults": defaults.model_dump(), "request": request}),
            run_config=RunConfig(tracing_disabled=True),
            max_turns=1,
        )
        return result.final_output_as(Preferences, raise_if_incorrect_type=True)


async def demo(*, model: str | Model = MODEL) -> None:
    traveler = Traveler()
    # These selections represent explicit actions in the app's settings screen.
    traveler.remember(Preferences(seat="aisle", meal="standard"))
    paris = Trip(traveler, overrides=Preferences(seat="window"))
    first = await paris.suggest("I'd like a vegetarian meal for Paris.", model=model)

    # The traveler confirms only the meal for future trips.
    traveler.remember(Preferences(meal="vegetarian"))
    second = await Trip(traveler).suggest("Use my usual choices for Rome.", model=model)

    traveler.forget()
    last = await Trip(traveler).suggest("Use my usual choices for Lima.", model=model)

    for label, actual, expected in [
        ("Paris", first, Preferences(seat="window", meal="vegetarian")),
        ("Rome", second, Preferences(seat="aisle", meal="vegetarian")),
        ("Lima", last, Preferences()),
    ]:
        print(label, actual.model_dump_json())
        if actual != expected:
            raise RuntimeError(
                f"Unexpected suggestion for {label}, expected {expected}"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Make three paid model calls"
    )
    args = parser.parse_args()
    if not args.live:
        parser.print_help()
    elif not os.getenv("OPENAI_API_KEY"):
        parser.error("Set OPENAI_API_KEY to run the live example.")
    else:
        asyncio.run(demo())
