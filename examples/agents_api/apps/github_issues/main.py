# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai>=3.72.0",
#     "httpx>=0.29.0",
#     "docker>=7.2.0",
#     "fastapi>=0.167.0",
#     "python-dotenv>=1.2.4",
#     "uvicorn>=0.56.0",
# ]
# ///

"""Receive GitHub issue webhooks or investigate the included issue."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import ExitStack
from pathlib import Path
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request

# Support direct execution from any working directory.
if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))


from examples.agents_api.apps.github_issues.agent import (
    finish_before_cancelling,
    investigate_issue,
)
from examples.agents_api.apps.github_issues.github import (
    clone_repository,
    post_findings,
    verify_signature,
)

EXAMPLE_DIR = Path(__file__).resolve().parent
IN_FLIGHT: set[str] = set()
POST_ATTEMPTS: set[str] = set()


async def request_cleanup() -> AsyncIterator[ExitStack]:
    # A request-scoped dependency outlives the background task and also runs
    # when sending the response fails before the task can start.
    with ExitStack() as cleanup:
        yield cleanup


async def handle_github_event(event: dict[str, Any], delivery: str = "") -> None:
    issue = event["issue"]
    clone_url = event["repository"]["clone_url"]
    with tempfile.TemporaryDirectory(
        prefix=".agent-github-", dir=EXAMPLE_DIR
    ) as directory:
        workspace = Path(directory) / "repository"
        await finish_before_cancelling(
            asyncio.to_thread(clone_repository, clone_url, workspace)
        )
        result = await investigate_issue(issue, workspace)
        findings = result["findings"]

    # GitHub can save the comment even if we never receive the response.
    if delivery:
        POST_ATTEMPTS.add(delivery)
    await post_findings(issue, findings)


app = FastAPI(title="GitHub issue investigator")


@app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    tasks: BackgroundTasks,
    cleanup: Annotated[ExitStack, Depends(request_cleanup, scope="request")],
) -> dict[str, str]:
    body = await request.body()
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
    signature = request.headers.get("x-hub-signature-256", "")
    if not secret or not verify_signature(body, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")

    delivery = request.headers.get("x-github-delivery", "")
    if delivery in IN_FLIGHT or delivery in POST_ATTEMPTS:
        return {"status": "already_processed"}

    event = json.loads(body)
    event_name = request.headers.get("x-github-event", "")
    if event_name != "issues" or event.get("action") not in {
        "opened",
        "edited",
        "reopened",
    }:
        return {"status": "ignored"}

    if delivery:
        IN_FLIGHT.add(delivery)
        cleanup.callback(IN_FLIGHT.discard, delivery)
    tasks.add_task(handle_github_event, event, delivery)
    return {"status": "accepted"}


async def investigate_sample_issue() -> None:
    event = json.loads((EXAMPLE_DIR / "sample_event.json").read_text())
    with tempfile.TemporaryDirectory(
        prefix=".agent-github-", dir=EXAMPLE_DIR
    ) as directory:
        workspace = Path(directory) / "repository"
        shutil.copytree(
            EXAMPLE_DIR / "sample_repository",
            workspace,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        result = await investigate_issue(event["issue"], workspace)
        print(result["findings"])


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Investigate new GitHub issues with Agents API."
    )
    parser.add_argument(
        "--issue", action="store_true", help="Investigate the included issue."
    )
    args = parser.parse_args()
    load_dotenv(EXAMPLE_DIR / ".env")
    if args.issue:
        asyncio.run(investigate_sample_issue())
        return

    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8002)


if __name__ == "__main__":
    main()
