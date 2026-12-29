"""Inspect the published run offline or collect fresh traces and derive new evals."""

import argparse
import csv
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
CASES = (
    "financial_risk",
    "revenue_quality",
    "customer_concentration",
    "security_readiness",
    "unsupported_metrics",
)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def inputs():
    docs = read(HERE / "dataroom.json")
    bank = read(HERE / "questions.json")
    feedback = read(HERE / "feedback.json")
    if set(feedback) != set(CASES) or len(
        {f["question"] for f in feedback.values()}
    ) != len(CASES):
        raise ValueError("Expected five distinct questions with reviewer notes.")
    for note in feedback.values():
        if (
            note["question"] not in bank
            or not note["summary"].strip()
            or not note["required"]
            or not note["prohibited"]
        ):
            raise ValueError("Check feedback before generating traces.")
    if len(docs) != 23 or not all(k.strip() and v.strip() for k, v in docs.items()):
        raise ValueError("Incomplete synthetic data room.")
    return docs, feedback


def revenue_gap(docs):
    """Independently check the two adjustments in this fictional data room, in millions."""
    rows = csv.DictReader(docs["financials/arr_bridge.csv"].splitlines())
    (finance,) = [
        Decimal(r["value_m"]) for r in rows if r["metric"] == "ending_arr_2025_m"
    ]
    (board,) = re.findall(r"FY2025 ending ARR: \$([\d.]+)M", docs["board_deck.md"])
    adjustments = re.findall(
        r"\$([\d.]+)M",
        docs["financials/revenue_recognition_notes.md"].split("RevOps")[0],
    )
    if len(adjustments) != 2:
        raise ValueError("Review the definition of the two adjustments.")
    gap = Decimal(board) - finance
    return gap, gap - sum(map(Decimal, adjustments))


def span(
    trace_id,
    name,
    evidence,
    *,
    span_id=None,
    parent="",
    start=None,
    end=None,
    error=False,
):
    """Represent a local SDK span or an annotation in HALO's JSONL format."""
    now = datetime.now(UTC).isoformat()
    return {
        "trace_id": trace_id,
        "span_id": span_id or uuid4().hex[:16],
        "parent_span_id": parent,
        "name": name,
        "kind": "SPAN_KIND_INTERNAL",
        "start_time": start or now,
        "end_time": end or now,
        "status": {"code": "STATUS_CODE_ERROR" if error else "STATUS_CODE_OK"},
        "resource": {"attributes": {"service.name": "diligence-analyst"}},
        "scope": {"name": "agent-improvement"},
        "attributes": {
            "inference.project_id": "diligence",
            "inference.agent_name": "diligence-analyst",
            "inference.observation_kind": name,
            "output.value": json.dumps(evidence, ensure_ascii=False),
        },
    }


def replay():
    """Restore exactly the excerpts displayed in the historical notebook."""
    rows = read(HERE / "saved/run.json")
    if [row["case"] for row in rows] != list(CASES):
        raise ValueError("Missing, reordered or duplicate saved cases.")
    return (
        rows,
        {"mode": "saved", "source": "c57984af", "outputs": "Published excerpts only"},
        [],
    )


def export(out, rows, config, spans, feedback, docs):
    ids = {r["trace_id"] for r in rows}
    if (
        len(ids) != len(CASES)
        or [r["case"] for r in rows] != list(CASES)
        or any(not re.fullmatch("[0-9a-f]{32}", t) for t in ids)
        or any(type(r["passed"]) is not bool for r in rows)
    ):
        raise ValueError("Invalid trace identities or incomplete grades.")
    if config["mode"] == "live" and {s["trace_id"] for s in spans} != ids:
        raise ValueError("SDK spans do not match the runs.")
    for row in rows:
        tid = row["trace_id"]
        row["review"] = feedback[row["case"]]
        spans.append(span(tid, "reviewed_run", row))
    passed = sum(r["passed"] for r in rows)
    summary = {
        "mode": config["mode"],
        "passed": passed,
        "total": len(rows),
        "traces": {r["case"]: r["trace_id"] for r in rows},
    }
    harness = span(uuid4().hex, "harness.config", config)
    spans.append(harness)
    if config["mode"] == "live":
        # HALO truncates long attributes. Keep each file independently readable.
        for filename, content in docs.items():
            spans.append(
                span(
                    harness["trace_id"],
                    "source.record",
                    {"filename": filename, "content": content},
                    parent=harness["span_id"],
                )
            )
    spans.append(span(uuid4().hex, "evaluation.summary", summary))
    write(out / "runs.json", rows)
    with (out / "halo_optimization_context.jsonl").open(
        "x", encoding="utf-8"
    ) as stream:
        for record in spans:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return summary


def run(out, live=False, suite=None):
    if suite and not live:
        raise ValueError("Frozen evaluations require a fresh live run.")
    docs, feedback = inputs()
    gap, residual = revenue_gap(docs)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    if live:
        from collect import collect

        rows, config, spans = collect(out, docs, feedback, suite)
    else:
        rows, config, spans = replay()
        feedback = {row["case"]: row["review"] for row in rows}
    summary = export(out, rows, config, spans, feedback, docs)
    if not live:
        report = (HERE / "saved/recommendations.txt").read_text(encoding="utf-8")
        with (out / "codex_handoff.md").open("x", encoding="utf-8") as stream:
            stream.write(
                "# Historical HALO excerpt for review\n\n"
                "These recommendations come from the published example. "
                "Review all evidence before making edits.\n\n" + report
            )
    print(f"{summary['mode']}: {summary['passed']}/{summary['total']} passed")
    print(
        f"Board vs finance: ${gap}M gap, ${residual}M unexplained (separate arithmetic check)"
    )
    print(f"Review {out / 'runs.json'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--live", action="store_true", help="Make paid model calls")
    parser.add_argument(
        "--suite",
        type=Path,
        help="Reuse a reviewed live suite instead of generating tests",
    )
    args = parser.parse_args()
    try:
        run(args.out, args.live, args.suite)
    except FileExistsError:
        parser.error("Use a new output directory for every run.")
    except (ValueError, KeyError, OSError, RuntimeError, TypeError) as exc:
        parser.error(
            f"Run incomplete ({type(exc).__name__}). Check inputs, dependencies and credentials."
        )
