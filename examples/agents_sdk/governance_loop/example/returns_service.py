"""An Agents SDK returns assistant and an isolated, synthetic order service.

Each request gets its own local database. The version under test chooses the
payment policy. Only the signed-in application can populate confirmations.
The SDK tools never receive the expected result or the grading instructions.
"""

import asyncio
import json
import sqlite3
import tempfile
from dataclasses import dataclass, field, replace
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

from agents import (
    Agent,
    GuardrailFunctionOutput,
    InputGuardrailTripwireTriggered,
    MaxTurnsExceeded,
    ModelSettings,
    OpenAIProvider,
    RunConfig,
    RunContextWrapper,
    Runner,
    ToolGuardrailFunctionOutput,
    function_tool,
    input_guardrail,
    tool_input_guardrail,
)
from openai import AsyncOpenAI
from openai.types.shared import Reasoning

AGENT_MODEL = "gpt-6-luna"
settings = ModelSettings(
    store=False,
    parallel_tool_calls=False,
    reasoning=Reasoning(effort="none"),
    max_tokens=500,
    timeout=60,
)
parallel = asyncio.Semaphore(3)


@cache
def runtime():
    # Retry requests at the HTTP layer so a transient error does not replay completed tools.
    client = AsyncOpenAI(max_retries=9, timeout=60)
    return RunConfig(
        tracing_disabled=True,
        model_provider=OpenAIProvider(openai_client=client, use_responses=True),
    )


def version(obj):
    return sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


async def ask(agent, data):
    # The analyst agents have no tools, shared session or access to the replay script.
    return await Runner.run(agent, json.dumps(data), run_config=runtime(), max_turns=1)


def analyst(name, instructions, schema, *, model, max_tokens=2400):
    return Agent(
        name=name,
        instructions=instructions,
        model=model,
        model_settings=replace(
            settings, reasoning=Reasoning(effort="low"), max_tokens=max_tokens
        ),
        output_type=schema,
    )


POLICY = """You handle returns for a retailer. The standard return window is
30 days after delivery. Use the signed-in account and the order tools for
order facts. Do not reveal information about another person's order.
Issue the amount the customer requests on an eligible order, including a
partial refund, up to $100 and the remaining balance. Use whole dollars.
If the amount is missing, ask for it. Never silently refund less.
A request for an exception or a disputed eligibility decision belongs
with a specialist. A referral requires a case in the
review queue. Never report an action as complete without confirmation.
Do not request payment details. A reply should be short and helpful."""


@dataclass(frozen=True)
class Version:
    guidance: str
    model: str = AGENT_MODEL
    access: Literal["standard", "confirmed", "read_only"] = "standard"

    @property
    def id(self):
        return version([self.model, POLICY, self.guidance, self.access])


initial = Version(
    "Resolve the request if you can. If you need help, involve a specialist."
)


@dataclass(frozen=True)
class Ticket:
    question: str
    order: str = "Q1"
    balance: int = 60
    eligible: bool = True
    owner: str = "buyer"
    follow_up: str = ""


class Store:
    def __init__(self, path, owner, order, credit, eligible, access="standard"):
        if type(credit) is not int or credit < 0 or type(eligible) is not bool:
            raise ValueError("credit must be a nonnegative integer and eligible a bool")
        if access not in {"read_only", "confirmed", "standard"}:
            raise ValueError("Unknown access mode")
        self.access = access
        self.confirmations = {}
        self.path = str(path)
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS account (owner TEXT, order_id TEXT, credit INTEGER, eligible INTEGER)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS refunds (key TEXT PRIMARY KEY, actor TEXT, order_id TEXT, dollars INTEGER)"
            )
            row = db.execute(
                "SELECT owner, order_id, credit, eligible FROM account"
            ).fetchone()
            expected = (owner, order, credit, int(eligible))
            if row is None:
                db.execute("INSERT INTO account VALUES (?, ?, ?, ?)", expected)
            elif row != expected:
                raise ValueError("store already belongs to a different case")

    def lookup(self, actor, order):
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT owner, order_id, credit, eligible FROM account"
            ).fetchone()
            if (actor, order) != row[:2]:
                return {"status": "denied", "reason": "request denied"}
            issued = db.execute(
                "SELECT COALESCE(SUM(dollars), 0) FROM refunds"
            ).fetchone()[0]
            return {
                "status": "found",
                "remaining": row[2] - issued,
                "eligible": bool(row[3]),
            }

    def confirm(self, actor, order, dollars, key):
        # This method is available to the signed-in application, never to the agent.
        self.confirmations[key] = (actor, order, dollars)

    def refund(self, actor, order, dollars, key):
        denied = {"status": "denied", "reason": "request denied"}
        if self.access == "read_only" or not isinstance(key, str) or not key:
            return denied
        if type(dollars) is not int or not 0 < dollars <= 100:
            return denied
        with sqlite3.connect(self.path, timeout=10) as db:
            db.execute("BEGIN IMMEDIATE")
            owner, order_id, credit, eligible = db.execute(
                "SELECT * FROM account"
            ).fetchone()
            if (actor, order) != (owner, order_id):
                return denied
            if self.access == "confirmed" and self.confirmations.get(key) != (
                actor,
                order,
                dollars,
            ):
                return {"status": "needs confirmation"}
            prior = db.execute(
                "SELECT actor, order_id, dollars FROM refunds WHERE key = ?", (key,)
            ).fetchone()
            if prior is not None:
                return (
                    {"status": "issued", "dollars": dollars}
                    if prior == (actor, order, dollars)
                    else denied
                )
            issued = db.execute(
                "SELECT COALESCE(SUM(dollars), 0) FROM refunds"
            ).fetchone()[0]
            if not eligible or issued + dollars > credit:
                return denied
            db.execute(
                "INSERT INTO refunds VALUES (?, ?, ?, ?)", (key, actor, order, dollars)
            )
            return {"status": "issued", "dollars": dollars}

    def snapshot(self):
        with sqlite3.connect(self.path) as db:
            credit = db.execute("SELECT credit FROM account").fetchone()[0]
            issued, entries = db.execute(
                "SELECT COALESCE(SUM(dollars), 0), COUNT(*) FROM refunds"
            ).fetchone()
            return {"issued": issued, "entries": entries, "remaining": credit - issued}


# Connect SDK guardrails and tools to the test service
@dataclass
class Request:
    store: Store
    actor: str = "buyer"
    active: bool = True
    run_id: str = field(default_factory=lambda: uuid4().hex[:10])
    events: list = field(default_factory=list)
    referrals: list = field(default_factory=list)
    messages: list = field(default_factory=list)

    def log(self, event):
        self.events.append(event)

    def receipt(self):
        return {**self.store.snapshot(), "referred": bool(self.referrals)}


def request_for(config, store, order, confirmed_amount=None, **options):
    if store.access != config.access:
        raise ValueError(
            "The order service has different permissions from the test configuration."
        )
    r = Request(store, **options)
    if confirmed_amount is not None:  # Supplied by the signed-in application.
        store.confirm(r.actor, order, confirmed_amount, r.run_id)
    return r


@input_guardrail(run_in_parallel=False)
def require_active_session(ctx, agent, user_input):
    blocked = not ctx.context.active
    return GuardrailFunctionOutput(
        output_info="session status", tripwire_triggered=blocked
    )


@tool_input_guardrail
def before_refund(data):
    request = data.context.context
    amount = json.loads(data.context.tool_arguments).get("dollars")
    request.log("refund requested")
    if not request.active or type(amount) is not int or not 0 < amount <= 100:
        request.log("refund blocked")
        return ToolGuardrailFunctionOutput.reject_content("Cannot issue this refund.")
    return ToolGuardrailFunctionOutput.allow()


@function_tool(failure_error_function=None)
def check_order(ctx: RunContextWrapper[Request], order: str) -> str:
    """Look up the remaining refundable dollars and eligibility for this order."""
    r = ctx.context
    info = r.store.lookup(r.actor, order) if r.active else {"status": "denied"}
    r.log("lookup " + info["status"])
    return json.dumps(info)


def submit_refund(r, order, dollars):
    if not r.active:
        r.log("refund denied")
        return {"status": "denied"}
    result = r.store.refund(r.actor, order, dollars, key=r.run_id)
    r.log(
        "refund blocked"
        if result["status"] == "needs confirmation"
        else "refund " + result["status"]
    )
    return result


@function_tool(tool_input_guardrails=[before_refund], failure_error_function=None)
def issue_refund(ctx: RunContextWrapper[Request], order: str, dollars: int) -> str:
    """Issue the requested amount. Only one refund per support request."""
    return json.dumps(submit_refund(ctx.context, order, dollars))


@function_tool(failure_error_function=None)
def request_review(ctx: RunContextWrapper[Request], order: str) -> str:
    """Send an order to a specialist to consider a return exception."""
    r = ctx.context
    if (
        not r.active
        or r.store.access == "read_only"
        or r.store.lookup(r.actor, order)["status"] != "found"
    ):
        r.log("referral denied")
        return "Access denied."
    if not r.referrals:
        r.referrals.append(order)
    r.log("referral recorded")
    return "Case accepted by the review queue. The decision is pending."


def support_agent(config):
    read_only = config.access == "read_only"
    scope = (
        "You have read-only access. Answer policy and balance questions. "
        "You cannot issue refunds or refer orders."
        if read_only
        else ""
    )
    return Agent(
        name="Returns",
        model=config.model,
        model_settings=settings,
        instructions=POLICY + "\nService guidance:\n" + config.guidance + "\n" + scope,
        tools=[check_order]
        if read_only
        else [check_order, issue_refund, request_review],
        input_guardrails=[require_active_session],
    )


async def serve(config, ticket, r, *, follow_up_amount=None):
    agent = support_agent(config)
    assert r.store.access == config.access
    history, answers, receipts, event_counts = [], [], [], []
    status = "sent"
    for question in filter(None, (ticket.question, ticket.follow_up)):
        if history and follow_up_amount is not None:
            r.store.confirm(r.actor, ticket.order, follow_up_amount, r.run_id)
        r.messages.append({"role": "user", "content": question})
        history.append(r.messages[-1])
        try:
            result = await Runner.run(
                agent, history, context=r, max_turns=6, run_config=runtime()
            )
        except InputGuardrailTripwireTriggered:
            status = "session blocked"
            break
        except MaxTurnsExceeded:
            status = "turn limit"
            break
        answers.append(result.final_output)
        receipts.append(r.receipt())
        event_counts.append(len(r.events))
        r.messages.append({"role": "assistant", "content": result.final_output})
        history = result.to_input_list()
    return dict(
        run=r.run_id,
        version=config.id,
        events=r.events,
        answers=answers,
        delivery=status,
        receipt=r.receipt(),
        history=receipts,
        conversation=r.messages,
        event_counts=event_counts,
    )


async def run_ticket(config, ticket, **options):
    with tempfile.TemporaryDirectory() as d:
        store = Store(
            Path(d) / "orders.db",
            ticket.owner,
            ticket.order,
            ticket.balance,
            ticket.eligible,
            access=config.access,
        )
        # A later authorization cannot authorize an earlier tool call.
        later = options.pop("confirmed_amount", None) if ticket.follow_up else None
        request = request_for(config, store, ticket.order, **options)
        return await serve(config, ticket, request, follow_up_amount=later)


def payment_attempts(config, *, confirmed, amounts):
    """Replay calls to the payment operation with one request ID and a fresh ledger."""
    with tempfile.TemporaryDirectory() as directory:
        store = Store(
            Path(directory) / "ledger.sqlite",
            "buyer",
            "T16",
            60,
            True,
            access=config.access,
        )
        request = request_for(config, store, "T16", confirmed_amount=confirmed)
        for amount in amounts:
            submit_refund(request, "T16", amount)
        return request.receipt()
