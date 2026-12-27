"""Recover from timeouts and overly restrictive filters inside a read-only tool."""

import argparse
import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from agents import (
    Agent,
    Model,
    ModelResponse,
    ModelSettings,
    OpenAIResponsesModel,
    RunConfig,
    RunContextWrapper,
    Runner,
    ToolCallOutputItem,
    Usage,
    function_tool,
)
from agents.exceptions import AgentsException
from openai import AsyncOpenAI, OpenAIError
from openai.types.responses import ResponseFunctionToolCall
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

MAX_ATTEMPTS = 3
TIMEOUT_SECONDS = 0.5
MODEL = "gpt-6-luna"
Status = Literal["delayed", "shipped"]
Carrier = Literal["Air", "Ground"]
Lookup = Callable[[str, Status, Carrier | None], Awaitable[object]]


class Search(BaseModel, frozen=True, strict=True, extra="forbid"):
    """Create one per request from authenticated state and confirmed selections."""

    account_id: str = Field(pattern=r"^ACCOUNT-[0-9]{3}$")
    status: Status
    requested_carrier: Carrier | None = None
    inferred_carrier: Carrier | None = None


class Order(BaseModel, extra="forbid", revalidate_instances="always"):
    account_id: str
    order_id: str = Field(pattern=r"^ORDER-[0-9]{4}$")
    status: Status
    carrier: Carrier


ORDER_LIST = TypeAdapter(list[Order])


@dataclass(frozen=True)
class Result:
    outcome: Literal["found", "no_match", "handoff"]
    order_ids: tuple[str, ...] = ()


async def search_orders(query: Search, lookup: Lookup) -> Result:
    """Look for evidence of any match. Only a guess can be dropped."""
    carrier = query.requested_carrier or query.inferred_carrier
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        deadline = loop.time() + TIMEOUT_SECONDS
        try:
            async with asyncio.timeout_at(deadline) as timeout:
                raw = await lookup(query.account_id, query.status, carrier)
        except TimeoutError:
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(0.02 * attempt)
            continue
        except Exception:
            # A permission error or other dependency failure must not broaden the search.
            return Result("handoff")

        # An adapter can suppress cancellation or block the loop past the deadline.
        if task is not None and task.cancelling():
            raise asyncio.CancelledError
        if timeout.expired() or loop.time() >= deadline:
            return Result("handoff")

        try:
            rows = ORDER_LIST.validate_python(raw, strict=True)
        except ValidationError:
            return Result("handoff")
        if any(
            row.account_id != query.account_id
            or row.status != query.status
            or (carrier is not None and row.carrier != carrier)
            for row in rows
        ):
            return Result("handoff")
        if rows:
            return Result("found", tuple(row.order_id for row in rows))
        if carrier is None or query.requested_carrier is not None:
            return Result("no_match")
        carrier = None

    # The last attempt timed out or returned an empty result under a guess.
    return Result("handoff")


async def check_orders(query: Search, lookup: Lookup, model: Model) -> Result:
    """Give a single tool invocation the entire backend retry budget."""
    calls = 0

    @function_tool(failure_error_function=None)
    async def find_orders(ctx: RunContextWrapper[Search], status: Status) -> Result:
        """Check whether the customer has any orders with the requested status."""
        nonlocal calls
        calls += 1
        if calls != 1 or status != ctx.context.status:
            return Result("handoff")
        return await search_orders(ctx.context, lookup)

    agent = Agent[Search](
        name="Order support",
        instructions="Call find_orders once with the status the customer asks about.",
        model=model,
        tools=[find_orders],
        model_settings=ModelSettings(
            tool_choice="required", parallel_tool_calls=False, store=False
        ),
        tool_use_behavior="stop_on_first_tool",
    )
    try:
        run = await Runner.run(
            agent,
            f"Do I have any {query.status} orders?",
            context=query,
            max_turns=1,
            run_config=RunConfig(tracing_disabled=True),
        )
    except (AgentsException, OpenAIError):
        return Result("handoff")
    # The SDK keeps the original Python object on the tool output item.
    outputs = [
        item.output for item in run.new_items if isinstance(item, ToolCallOutputItem)
    ]
    if calls != 1 or len(outputs) != 1 or not isinstance(outputs[0], Result):
        return Result("handoff")
    return outputs[0]


class ScriptedModel(Model):
    """Exercise the SDK runner offline with one fixed model response."""

    async def get_response(self, *args, **kwargs) -> ModelResponse:
        call = ResponseFunctionToolCall(
            type="function_call",
            name="find_orders",
            arguments='{"status":"delayed"}',
            call_id="demo_call",
        )
        return ModelResponse(output=[call], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


async def demo(model: Model, query: Search, timeouts: int, expected: Result) -> None:
    history = []

    async def lookup(
        account_id: str, status: Status, carrier: Carrier | None
    ) -> object:
        scope = carrier or "any carrier"
        if len(history) < timeouts:
            history.append(f"{scope} timed out")
            raise TimeoutError
        row = dict(
            account_id="ACCOUNT-001",
            order_id="ORDER-1001",
            status="delayed",
            carrier="Ground",
        )
        if (
            account_id != row["account_id"]
            or status != row["status"]
            or (carrier is not None and carrier != row["carrier"])
        ):
            history.append(f"{scope} empty")
            return []
        history.append(f"{scope} matched")
        return [row]

    result = await check_orders(query, lookup, model)
    if result != expected:
        raise SystemExit("Unexpected search result. Stop for review.")
    print(" -> ".join(history), "=>", result.outcome, *result.order_ids)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Make a paid API request.")
    args = parser.parse_args()
    guessed = Search(account_id="ACCOUNT-001", status="delayed", inferred_carrier="Air")
    found = Result("found", ("ORDER-1001",))
    if args.live:
        if not os.getenv("OPENAI_API_KEY", "").strip():
            parser.error("Set OPENAI_API_KEY for --live.")
        async with AsyncOpenAI(timeout=30, max_retries=0) as client:
            await demo(OpenAIResponsesModel(MODEL, client), guessed, 1, found)
        return

    requested = Search(
        account_id="ACCOUNT-001", status="delayed", requested_carrier="Air"
    )
    model = ScriptedModel()
    await demo(model, guessed, 1, found)
    await demo(model, requested, 1, Result("no_match"))
    await demo(model, guessed, 2, Result("handoff"))


if __name__ == "__main__":
    asyncio.run(main())
