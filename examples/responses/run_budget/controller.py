"""Reserve the maximum model-token cost before drafting a support reply."""

import argparse
import json
import os
import re
from dataclasses import dataclass, field
from fractions import Fraction
from threading import Lock
from types import SimpleNamespace

from openai import OpenAI, OpenAIError

TICKET = "Order ORD-42 has shipped and arrives Friday. Write one short support reply including ORD-42 and Friday."
MILLION = 1_000_000


@dataclass(frozen=True)
class RateCard:
    """USD per million tokens for short requests and default cache retention."""

    model: str
    ordinary: Fraction
    cached: Fraction
    write: Fraction
    output: Fraction
    input_limit: int
    output_limit: int

    def __post_init__(self):
        if not all(
            type(rate) is Fraction and rate > 0
            for rate in (self.ordinary, self.cached, self.write, self.output)
        ):
            raise ValueError("Use positive, exact prices.")
        if (
            type(self.input_limit) is not int
            or self.input_limit < 1
            or type(self.output_limit) is not int
            or self.output_limit < 16
        ):
            raise ValueError("Invalid token limits.")

    def ceiling(self, count):
        if type(count) is not int or not 0 < count <= self.input_limit:
            raise ValueError("Unexpected input token count.")
        return (
            count * max(self.ordinary, self.cached, self.write)
            + self.output_limit * self.output
        ) / MILLION


EXAMPLE = RateCard(
    "example-model", Fraction(4), Fraction(2), Fraction(8), Fraction(20), 10_000, 250
)
# Standard, short context and 30-minute cache writes. Checked 2026-12-23.
# Recheck https://developers.openai.com/api/docs/pricing before using --live.
STANDARD = RateCard(
    "gpt-6.3-astra", Fraction(8), Fraction("0.40"), Fraction(10), Fraction(40), 100, 256
)


class BudgetExceeded(RuntimeError):
    """The proposed reservation exceeds the remaining balance."""


class UncertainCharge(RuntimeError):
    """Stop this run and reconcile its charges before continuing."""


@dataclass
class RunBudget:
    maximum: Fraction
    spent: Fraction = field(default_factory=Fraction, init=False)
    pending: Fraction = field(default_factory=Fraction, init=False)
    blocked: bool = field(default=False, init=False)
    _holds: dict[object, Fraction] = field(default_factory=dict, init=False, repr=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    def __post_init__(self):
        if type(self.maximum) is not Fraction or self.maximum <= 0:
            raise ValueError("Use a positive exact budget.")

    def reserve(self, amount):
        if type(amount) is not Fraction or amount <= 0:
            raise ValueError("Use a positive exact reservation.")
        with self._lock:
            if self.blocked:
                raise UncertainCharge("The run is blocked.")
            if self.spent + self.pending + amount > self.maximum:
                raise BudgetExceeded("Insufficient budget.")
            handle = object()
            self._holds[handle] = amount
            self.pending += amount
            return handle

    def settle(self, handle, amount):
        with self._lock:
            if type(handle) is not object or handle not in self._holds:
                raise ValueError("Unknown or already settled reservation.")
            if type(amount) is not Fraction or amount < 0:
                self.blocked = True
                raise UncertainCharge("Invalid charge.")
            held = self._holds.pop(handle)
            self.pending -= held
            self.spent += amount
            if amount > held:
                self.blocked = True
                raise UncertainCharge("Charge exceeds reservation.")

    def block(self):
        with self._lock:
            self.blocked = True


def actual_cost(usage, rates):
    """Price disjoint input categories. Reasoning is included in output."""
    details = usage.input_tokens_details
    cached = details.cached_tokens
    written = details.cache_write_tokens
    inputs = usage.input_tokens
    outputs = usage.output_tokens
    total = usage.total_tokens
    if any(
        type(n) is not int or n < 0 for n in (inputs, cached, written, outputs, total)
    ):
        raise UncertainCharge("Invalid usage.")
    ordinary = inputs - cached - written
    if (
        ordinary < 0
        or inputs == 0
        or inputs + outputs != total
        or inputs > rates.input_limit
        or outputs > rates.output_limit
    ):
        raise UncertainCharge("Inconsistent usage.")
    breakdown = getattr(details, "cache_write_tokens_details", None)
    if rates is STANDARD and written and breakdown is None:
        raise UncertainCharge("Unknown cache lifetime.")
    if breakdown is not None and (
        type(breakdown.ttl_12h_tokens) is not int
        or type(breakdown.ttl_30m_tokens) is not int
        or breakdown.ttl_12h_tokens != 0
        or breakdown.ttl_30m_tokens != written
    ):
        raise UncertainCharge("Unexpected cache lifetime.")
    return (
        ordinary * rates.ordinary
        + cached * rates.cached
        + written * rates.write
        + outputs * rates.output
    ) / MILLION


class OfflineResponses:
    """Replay the article's fictional usage without an SDK client."""

    def create(self, **kwargs):
        return SimpleNamespace(
            model=EXAMPLE.model,
            service_tier="default",
            status="completed",
            output_text="Order ORD-42 has shipped and should arrive Friday.",
            usage=SimpleNamespace(
                input_tokens=1200,
                output_tokens=200,
                total_tokens=1400,
                input_tokens_details=SimpleNamespace(
                    cached_tokens=400, cache_write_tokens=500
                ),
            ),
        )


def _send(client, count, budget):
    """Reserve before submission. Keep the hold if the charge is unknown."""
    if client is None:
        responses, rates = OfflineResponses(), EXAMPLE
    else:
        if client.max_retries != 0:
            raise ValueError("Disable retries.")
        responses, rates = client.responses, STANDARD
    hold = budget.reserve(rates.ceiling(count))
    try:
        reply = responses.create(
            **request(rates),
            max_output_tokens=rates.output_limit,
            service_tier="default",
            store=False,
        )
        if reply.model != rates.model or reply.service_tier != "default":
            raise UncertainCharge("Unexpected model or service tier.")
        cost = actual_cost(reply.usage, rates)
        text = reply.output_text
        if (
            reply.status != "completed"
            or reply.usage.input_tokens != count
            or not isinstance(text, str)
            or not text.strip()
        ):
            # A refusal or incomplete response can still incur a known charge.
            budget.block()
            budget.settle(hold, cost)
            raise UncertainCharge("No usable draft or input count changed.")
        budget.settle(hold, cost)
        return text
    except BaseException:
        # A timed-out or interrupted request might still have been billed.
        budget.block()
        raise


def request(rates):
    return {"model": rates.model, "input": TICKET, "reasoning": {"effort": "low"}}


def dollars(amount):
    # These two rate cards have at most seven decimal places per token.
    units = amount * 10_000_000
    if units.denominator != 1:
        raise ValueError("Unsupported price precision.")
    whole, part = divmod(units.numerator, 10_000_000)
    return f"{whole}.{part:07d}".rstrip("0").rstrip(".")


def offline_budget(value):
    """Accept positive dollar amounts that dollars() can print exactly."""
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,7})?", value):
        raise argparse.ArgumentTypeError("Use USD with up to seven decimal places.")
    amount = Fraction(value)
    if amount <= 0:
        raise argparse.ArgumentTypeError("Use a positive budget.")
    return amount


def demo(client=None, *, budget_usd=None):
    if client is None:
        rates, count = EXAMPLE, 1200
        budget = RunBudget(Fraction("0.02") if budget_usd is None else budget_usd)
    else:
        if budget_usd is not None:
            raise ValueError("Custom budgets are for offline runs only.")
        if client.max_retries != 0:
            raise ValueError("Disable retries.")
        rates = STANDARD
        count = client.responses.input_tokens.count(**request(rates)).input_tokens
        budget = RunBudget(rates.ceiling(count))

    text = None
    try:
        text = _send(client, count, budget)
        _send(client, count, budget)
    except BudgetExceeded:
        second_request = "skipped" if text is None else "blocked"
    else:
        second_request = "completed"
    return {
        "mode": "fixture" if client is None else "live",
        "model": rates.model,
        "reply": text,
        "input_tokens": count,
        "budget_usd": dollars(budget.maximum),
        "reservation_usd": dollars(rates.ceiling(count)),
        "spent_usd": dollars(budget.spent),
        "pending_usd": dollars(budget.pending),
        "second_request": second_request,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--budget-usd",
        type=offline_budget,
        help="Set the fictional offline budget in USD (default 0.02).",
    )
    mode.add_argument(
        "--live",
        action="store_true",
        help="Count tokens and make one paid model request.",
    )
    parser.add_argument(
        "--confirm-rates",
        action="store_true",
        help="Confirm STANDARD matches your current pricing.",
    )
    args = parser.parse_args(argv)
    if args.live != args.confirm_rates:
        parser.error(
            "Use --live and --confirm-rates together after checking current prices."
        )
    try:
        if args.live:
            if not os.environ.get("OPENAI_API_KEY", "").strip():
                parser.error("Set OPENAI_API_KEY for a live request.")
            with OpenAI(max_retries=0, timeout=60) as client:
                result = demo(client)
        else:
            result = demo(budget_usd=args.budget_usd)
    except (
        OpenAIError,
        OSError,
        RuntimeError,
        ValueError,
        AttributeError,
        TypeError,
    ) as error:
        parser.error(
            f"{type(error).__name__}. Stop this run and check usage before trying again."
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
