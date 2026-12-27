"""Price measured standard usage and compare the same tickets across routes."""

from math import ceil
from statistics import median
from typing import Literal

from pydantic import Field, model_validator

from support import FULL, SMALL, Action, StrictModel, Ticket

# Standard short-context text rates in USD per billion tokens. This keeps all
# arithmetic in integer nanodollars. Recheck https://developers.openai.com/api/docs/pricing.
# Ordinary input, cache read, ordinary 30-minute cache write, output.
RATES = {
    FULL: (8000, 400, 10000, 40000),
    SMALL: (100, 10, 125, 500),
}
PROFILES = ("full", "compact", "routed")


class Usage(StrictModel):
    inputs: int = Field(gt=0, le=272000)
    cached: int = Field(ge=0)
    written: int = Field(ge=0)
    outputs: int = Field(gt=0)

    @model_validator(mode="after")
    def disjoint_inputs(self):
        if self.cached + self.written > self.inputs:
            raise ValueError("Cache counts exceed input usage.")
        return self

    def cost(self, model: str) -> int:
        ordinary, read, write, output = RATES[model]
        return (
            (self.inputs - self.cached - self.written) * ordinary
            + self.cached * read
            + self.written * write
            + self.outputs * output
        )


class Result(StrictModel):
    model: str
    action: Action
    judge_passed: bool
    elapsed_ms: int = Field(ge=0)
    calls: list[Usage] = Field(min_length=2, max_length=2)


class Trial(StrictModel):
    ticket_id: str
    runs: dict[Literal["full", "compact", "routed"], Result]
    judge: Usage


def usd(nanodollars: int) -> float:
    return nanodollars / 1_000_000_000


def summarize(
    tickets: list[Ticket], expected: dict[str, Action], trials: list[Trial]
) -> dict:
    """A route without a small-model attempt reuses that ticket's compact result."""
    ids = {t.ticket_id for t in tickets}
    if (
        not ids
        or len(ids) != len(tickets)
        or set(expected) != ids
        or {t.ticket_id for t in trials} != ids
        or len(trials) != len(ids)
    ):
        raise ValueError("Require exactly one trial and grade per ticket.")
    measured = {trial.ticket_id: trial.runs for trial in trials}
    for ticket in tickets:
        models = {"full": FULL, "compact": FULL}
        if ticket.try_small():
            models["routed"] = SMALL
        if {k: r.model for k, r in measured[ticket.ticket_id].items()} != models:
            raise ValueError("Missing, extra or incorrectly routed results.")

    profiles = {}
    for profile in PROFILES:
        misses = []
        durations = []
        cost = inputs = outputs = cached = written = 0
        for key, runs in measured.items():
            result = runs.get(profile, runs["compact"])
            if result.action != expected[key] or not result.judge_passed:
                misses.append(key)
            durations.append(result.elapsed_ms)
            for usage in result.calls:
                cost += usage.cost(result.model)
                inputs += usage.inputs
                cached += usage.cached
                written += usage.written
                outputs += usage.outputs
        profiles[profile] = {
            "passed": len(tickets) - len(misses),
            "failed_tickets": misses,
            "input_tokens": inputs,
            "cache_reads": cached,
            "cache_writes": written,
            "output_tokens": outputs,
            "estimated_usd": usd(cost),
            "median_ms": median(durations),
            "p95_ms": sorted(durations)[ceil(0.95 * len(tickets)) - 1],
        }
    # Profile totals are alternative deployments. Charge each actual call only once.
    agent_cost = sum(
        usage.cost(run.model)
        for trial in trials
        for run in trial.runs.values()
        for usage in run.calls
    )
    judge_cost = sum(trial.judge.cost(FULL) for trial in trials)
    return {
        "tickets": len(tickets),
        "profiles": profiles,
        "all_passed": all(not row["failed_tickets"] for row in profiles.values()),
        "experiment_requests": sum(2 * len(t.runs) + 1 for t in trials),
        "agent_estimate_usd": usd(agent_cost),
        "judge_estimate_usd": usd(judge_cost),
        "experiment_estimate_usd": usd(agent_cost + judge_cost),
    }
