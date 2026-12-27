"""One trajectory check for recorded and live plugin calls."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from server import SERIES, IndicatorQuery, resolve

HERE = Path(__file__).resolve().parent


def load_cases(path: Path) -> list[dict]:
    """Check case identities before either runner keys results by name."""
    cases = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases.json must contain a nonempty list of cases.")
    names = set()
    for case in cases:
        name = case.get("name") if isinstance(case, dict) else None
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Case names must be unique, nonblank strings.")
        names.add(name)
    return cases


CASES = load_cases(HERE / "cases.json")
RECORDINGS = {
    "standalone": "l2-trace.json",
    "codex": "l3-trace-before.json",
    "codex-guided": "l3-trace-after.json",
}


@dataclass
class Trace:
    calls: list[dict]
    answer: str
    completed: bool


def top_ids(result: dict) -> set[str]:
    ranked = result["candidates"]
    best = max((c["confidence"] for c in ranked), default=None)
    return {c["series_id"] for c in ranked if c["confidence"] == best}


def check_resolver(case: dict) -> bool:
    result = resolve([IndicatorQuery(indicator=case["indicator"])])
    return top_ids(result["results"][0]) == set(case["top"])


def check_resolution(case: dict, arguments: dict, result: dict) -> bool:
    """Keep the fixture response tied to the specific request, including ties."""
    if set(arguments) != {"indicators"} or not isinstance(
        arguments["indicators"], list
    ):
        return False
    indicators = [IndicatorQuery.model_validate(x) for x in arguments["indicators"]]
    if not indicators or any(not x.indicator.strip() for x in indicators):
        return False
    if result != resolve(indicators):
        return False
    # Many unrelated queries also return an empty list. Require the gap topic.
    if not case["top"] and not all(
        re.search(r"\b(cpi|consumer price index)\b", x.indicator, re.I)
        for x in indicators
    ):
        return False
    return all(top_ids(row) == set(case["top"]) for row in result["results"])


def grade(case: dict, trace: Trace) -> str:
    """Return the first policy violation, or PASS. Answer accuracy is out of scope."""
    if (
        trace.completed is not True
        or not isinstance(trace.answer, str)
        or not trace.answer.strip()
    ):
        return "no completed answer"
    expected = case["top"]
    resolved = fetched = False
    for call in trace.calls:
        args, result = call.get("arguments"), call.get("result")
        if (
            not isinstance(args, dict)
            or not isinstance(result, dict)
            or call.get("error")
        ):
            return "invalid tool result"
        if call.get("name") == "resolve":
            try:
                if fetched or not check_resolution(case, args, result):
                    return "wrong resolution or order"
            except ValueError:
                return "invalid indicator"
            resolved = True
        elif call.get("name") == "fetch_bls_data":
            if (
                not resolved
                or fetched
                or len(expected) != 1
                or args != {"series_ids": expected}
            ):
                return "unexpected fetch"
            if not SERIES.get(expected[0], {}).get("data") or result != {
                "data": [{"series_id": expected[0], **SERIES[expected[0]]}]
            }:
                return "missing or incorrect observations"
            fetched = True
        else:
            return "unexpected tool"
    if not resolved:
        return "missing resolve"
    if len(expected) == 1 and not fetched:
        return "missing fetch"
    return "PASS"


def codex_trace(items: list[dict], answer: str) -> Trace:
    calls = []
    for item in items:
        if item["type"] != "mcp_tool_call":
            continue
        result = item.get("result") or {}
        if (
            item.get("server") != "bls-mcp"
            or item.get("status") != "completed"
            or item.get("error")
            or result.get("is_error")
            or result.get("isError")
        ):
            raise ValueError("Unexpected or failed MCP call.")
        calls.append(
            {
                "name": item["tool"],
                "arguments": item["arguments"],
                "result": result["structured_content"],
            }
        )
    return Trace(calls, answer, True)


def recorded(label: str, rows: list[dict]) -> dict[str, Trace]:
    """Match Promptfoo rows by name and query. Never trust a stored verdict."""
    expected = {case["name"]: case["query"] for case in CASES}
    traces = {}
    for row in rows:
        name = row["testCase"]["description"]
        if (
            name in traces
            or name not in expected
            or row["vars"]["query"] != expected[name]
        ):
            raise ValueError("Duplicate or mismatched recording.")
        response = row["response"]
        # Promptfoo also stores a failing assertion in row["error"].
        if response.get("error") or row.get("failureReason", 0) not in (0, 1):
            raise ValueError("Provider error in recording.")
        raw = response["output" if label == "standalone" else "raw"]
        if isinstance(raw, str):
            raw = json.loads(raw)
        if label == "standalone":
            traces[name] = Trace(raw["tool_calls"], raw["answer"], raw["completed"])
        else:
            traces[name] = codex_trace(raw["items"], raw["finalResponse"])
    if traces.keys() != expected.keys():
        raise ValueError("Missing case in recording.")
    return traces


def replay(label: str) -> dict[str, Trace]:
    path = HERE / "data" / RECORDINGS[label]
    return recorded(
        label, json.loads(path.read_text(encoding="utf-8"))["results"]["results"]
    )
