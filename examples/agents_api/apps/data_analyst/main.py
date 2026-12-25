# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai==3.76.1",
#     "fastapi==0.168.1",
#     "psycopg[binary]==3.3.10",
#     "pydantic==2.14.4",
#     "python-dotenv==1.2.4",
#     "uvicorn==0.58.0",
# ]
# ///

"""Serve the data analyst UI or run a single question."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import Response
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel

# Support direct execution from any working directory.
if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))


from examples._frontend import ensure_frontend
from examples.agents_api.apps.data_analyst.agent import DataAnalyst
from examples.agents_api.apps.data_analyst.warehouse import Warehouse

EXAMPLE_DIR = Path(__file__).resolve().parent
FRONTEND = EXAMPLE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with AsyncOpenAI() as client:
        app.state.analyst = DataAnalyst(
            client, Warehouse(demo_directory=getattr(app.state, "demo_directory", None))
        )
        try:
            yield
        finally:
            await app.state.analyst.close()


app = FastAPI(title="Data agent", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def check_origin(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # A page on another origin must not spend the local analyst's API budget.
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        return Response(status_code=403)
    return await call_next(request)


class Question(BaseModel):
    question: str
    conversation_id: str | None = None


class Memory(BaseModel):
    note: str
    scope: str = "personal"


# CLI questions and API tests do not need a frontend build.
app.frontend("/", directory=FRONTEND / "dist", check_dir=False, fallback=None)


@app.get("/api/warehouse")
async def warehouse_summary() -> dict[str, Any]:
    analyst: DataAnalyst = app.state.analyst
    return analyst.warehouse.summary()


@app.get("/api/memories")
async def list_memories() -> dict[str, Any]:
    analyst: DataAnalyst = app.state.analyst
    return {"memories": analyst.warehouse.memory.list()}


@app.post("/api/memories")
async def create_memory(memory: Memory) -> dict[str, Any]:
    analyst: DataAnalyst = app.state.analyst
    try:
        return analyst.warehouse.memory.save(
            {"note": memory.note, "scope": memory.scope}
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.delete("/api/memories/{memory_id}")
async def delete_memory(memory_id: str) -> dict[str, Any]:
    analyst: DataAnalyst = app.state.analyst
    try:
        analyst.warehouse.memory.delete(memory_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"memories": analyst.warehouse.memory.list()}


@app.post("/api/ask")
async def ask(question: Question) -> dict[str, Any]:
    analyst: DataAnalyst = app.state.analyst
    try:
        return await analyst.answer(question.question, question.conversation_id)
    except (PermissionError, ValueError):
        raise HTTPException(
            status_code=400, detail="Check the question or start a new conversation."
        ) from None
    except (OpenAIError, RuntimeError):
        raise HTTPException(
            status_code=502, detail="The analyst could not complete this question."
        ) from None


async def run_prompt(prompt: str, demo_directory: Path | None = None) -> None:
    async with AsyncOpenAI() as client:
        analyst = DataAnalyst(client, Warehouse(demo_directory=demo_directory))
        try:
            result = await analyst.answer(prompt)
            print(result["answer"])
            queries = cast(list[str], result["queries"])
            if queries:
                print("\nSQL executed:")
                for query in queries:
                    print(query)
        finally:
            await analyst.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ask questions about a read-only data warehouse."
    )
    parser.add_argument(
        "--prompt", metavar="QUESTION", help="Run one warehouse investigation."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Use synthetic signups and temporary corrections. Answers still use the paid API.",
    )
    args = parser.parse_args()
    if args.prompt is not None and not args.prompt.strip():
        parser.error("Enter a non-empty question for --prompt.")
    if not args.demo:
        load_dotenv(EXAMPLE_DIR / ".env")
    with TemporaryDirectory() if args.demo else nullcontext() as directory:
        demo_directory = Path(directory) if directory else None
        if args.prompt is not None:
            try:
                asyncio.run(run_prompt(args.prompt, demo_directory))
            except OpenAIError as error:
                # Keep response bodies and account details out of terminal logs.
                message = (
                    f"Agents API request failed ({type(error).__name__}). "
                    "Check OPENAI_API_KEY, session permissions and model access."
                )
                if getattr(error, "__notes__", None):
                    message += " Check for sessions that may still need cleanup."
                raise SystemExit(message) from None
            return

        import uvicorn

        ensure_frontend(FRONTEND, FRONTEND)
        app.state.demo_directory = demo_directory
        uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
