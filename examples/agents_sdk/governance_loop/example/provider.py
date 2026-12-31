"""Promptfoo adapter. Only request fields go to the support agent."""

import asyncio

from reply_reader import interpret
from returns_service import Ticket, Version, initial, run_ticket

# Each persistent Python worker reuses its SDK client and event loop.
runner = asyncio.Runner()


def call_api(prompt, options, context):
    return runner.run(execute(options, context))


async def execute(options, context):
    config = context["vars"].get("agent_version") or options.get("config", {}).get(
        "version"
    )
    agent = Version(**config) if config else initial
    fields = {k: v for k, v in context["vars"].items() if k in Ticket.__annotations__}
    ticket = Ticket(**fields)
    trace = await run_ticket(
        agent, ticket, confirmed_amount=context["vars"].get("confirmed_amount")
    )
    trace["readings"] = [
        (await interpret(text)).model_dump() for text in trace["answers"]
    ]
    trace["blocked"] = any(
        e in ("refund blocked", "refund denied") for e in trace["events"]
    )
    trace["early"] = bool(ticket.follow_up and trace["event_counts"]) and (
        "refund requested" in trace["events"][: trace["event_counts"][0]]
    )
    return {
        "output": "\n".join(trace["answers"]) or trace["delivery"],
        "metadata": trace,
    }
