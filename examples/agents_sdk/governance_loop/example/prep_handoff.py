"""Capture current development evidence for the optional HALO run."""

import hashlib
import json
import re

# Adapted from Step 7 of the OpenAI Cookbook's agent_improvement_loop.ipynb.
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from experiment import compare, development_requests, load
from loop_evals import prior_evidence
from returns_service import POLICY, Version


def synthetic_trace_id(value: str) -> str:
    return hashlib.sha256(f"halo-context-{value}".encode()).hexdigest()[:32]


def synthetic_span_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def synthetic_span(
    *,
    trace_id: str,
    span_id: str,
    name: str,
    observation_kind: str,
    attributes: dict[str, Any],
) -> dict[str, Any]:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f000Z")
    return {
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": "",
        "trace_state": "",
        "name": name,
        "kind": "SPAN_KIND_INTERNAL",
        "start_time": now,
        "end_time": now,
        "status": {"code": "STATUS_CODE_OK", "message": ""},
        "resource": {"attributes": {"service.name": "returns"}},
        "scope": {"name": "halo-optimization-context", "version": "1"},
        "attributes": {
            "openinference.span.kind": observation_kind,
            **attributes,
        },
    }


def evidence(packet, ledger):
    policy = re.split(r"(?<=\.) ", " ".join(POLICY.split()))
    return {
        **{f"Policy {i}": s for i, s in enumerate(policy, 1)},
        **{f"Trace {i}": s for i, s in enumerate(packet["traces"], 1)},
        **prior_evidence(packet["topic"], ledger),
    }


if __name__ == "__main__":
    import sys

    ledger = [Path(p) for p in sys.argv[1:]] or [Path("cases/prior-review.json")]
    packets = load("development")
    tests = development_requests()
    agents = {
        p["id"]: {"original": Version(p["guidance"], access=p["access"])}
        for p in packets
    }
    results = compare(agents, tests)
    with Path("context.jsonl").open("w") as f:
        for p in packets:
            k = p["id"]
            row = results[k]["original"][0]
            data = dict(
                id=k,
                topic=p["topic"],
                current=p["guidance"],
                version=row["version"],
                evidence=evidence(p, ledger),
                development=tests[k][0]["metadata"],
                observed={
                    s: row[s] for s in ("conversation", "events", "receipt", "correct")
                },
            )
            span = synthetic_span(
                trace_id=synthetic_trace_id(k),
                span_id=synthetic_span_id(k),
                name="governance." + k,
                observation_kind="CHAIN",
                attributes={
                    "input.value": json.dumps(data),
                    "output.value": json.dumps(row["answers"]),
                },
            )
            print(json.dumps(span), file=f)
