"""Compare a deterministic resolver, a Responses tool loop, and a Codex plugin."""

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import AsyncOpenAI

if sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from codex_plugin import MODEL, run_codex  # noqa: E402
from grading import CASES, HERE, RECORDINGS, Trace, check_resolver, grade, replay  # noqa: E402
from server import GUIDANCE  # noqa: E402


async def standalone(api, session, query: str) -> Trace:
    """Make at most five Responses requests for one question."""
    tools = [
        {
            "type": "function",
            "name": t.name,
            "description": t.description or "",
            "parameters": t.inputSchema,
            "strict": False,
        }
        for t in (await session.list_tools()).tools
    ]
    if {t["name"] for t in tools} != {"resolve", "fetch_bls_data"}:
        raise ValueError("Wrong MCP tools.")
    history = [{"role": "user", "content": query}]
    calls = []
    for step in range(5):
        response = await api.responses.create(
            model=MODEL,
            instructions=GUIDANCE,
            tools=tools,
            input=history,
            parallel_tool_calls=False,
            store=False,
            include=["reasoning.encrypted_content"],
        )
        if response.status != "completed":
            raise RuntimeError("Incomplete API response.")
        pending = [item for item in response.output if item.type == "function_call"]
        if not pending:
            return Trace(calls, response.output_text, True)
        if step == 4:
            break
        history.extend(item.model_dump(exclude_none=True) for item in response.output)
        for call in pending:
            if call.name not in {"resolve", "fetch_bls_data"}:
                raise ValueError("Unknown tool.")
            args = json.loads(call.arguments)
            result = await session.call_tool(call.name, args)
            if result.isError or result.structuredContent is None:
                raise RuntimeError("MCP call failed.")
            calls.append(
                {
                    "name": call.name,
                    "arguments": args,
                    "result": result.structuredContent,
                }
            )
            history.append(
                {
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": json.dumps(result.structuredContent),
                }
            )
    raise RuntimeError("Exceeded the tool loop limit.")


async def run_standalone() -> dict[str, Trace]:
    params = StdioServerParameters(
        command=sys.executable, args=["-I", str(HERE / "server.py")]
    )
    async with (
        AsyncOpenAI(timeout=60, max_retries=0) as api,
        stdio_client(params) as streams,
        ClientSession(*streams) as session,
    ):
        await session.initialize()
        return {
            case["name"]: await standalone(api, session, case["query"])
            for case in CASES
        }


def report(label: str, traces: dict[str, Trace]) -> None:
    passed = 0
    if not any(t.calls for t in traces.values()):
        raise RuntimeError("No MCP activity.")
    for case in CASES:
        name = case["name"]
        trace = traces[name]
        verdict = grade(case, trace)
        passed += verdict == "PASS"
        print(f"  {name} ({len(trace.calls)} calls) {verdict}")
    print(f"{label} {passed}/{len(CASES)}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use paid API requests and the installed Codex CLI.",
    )
    args = parser.parse_args()
    if args.live and (
        not os.getenv("OPENAI_API_KEY", "").strip() or not shutil.which("codex")
    ):
        parser.error("Live mode requires OPENAI_API_KEY and Codex CLI on PATH.")
    if not all(check_resolver(case) for case in CASES):
        raise SystemExit("Resolver disagrees with cases.json.")
    print(f"resolver {len(CASES)}/{len(CASES)}", flush=True)
    for label in RECORDINGS:
        mode = "live" if args.live else "recorded"
        print(f"Running {mode} {label}", flush=True)
        try:
            if not args.live:
                traces = replay(label)
            elif label == "standalone":
                traces = asyncio.run(run_standalone())
            else:
                traces = {
                    case["name"]: run_codex(
                        case["query"], guided=label == "codex-guided"
                    )
                    for case in CASES
                }
            report(f"{mode} {label}", traces)
        except Exception as exc:
            # Provider failures may include prompts and authentication details.
            raise SystemExit(
                f"{label} could not finish ({type(exc).__name__}). See README.md."
            ) from None


if __name__ == "__main__":
    main()
