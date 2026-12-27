# Turn a new GitHub issue into an investigation

Someone opens an issue. Your agent checks out the repository, reproduces the problem in an isolated sandbox, and posts a useful investigation back to GitHub.

## Why use the Agents API?

The issue webhook starts the investigation without a developer opening a chat.
An Agents API session gives the agent access to the checked-out repository and
test commands. Your application verifies the trigger, posts the report, and
releases the workspace. Each issue gets its own sandbox.

![GitHub investigation workflow: receive an issue webhook, inspect the repository in a sandbox, and post findings on the issue.](assets/workflow.svg)

## What you need

- Python 3.14+ and `uv`.
- A sandbox: self-hosted Docker or a [third-party provider](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted#sandbox-providers).
- An OpenAI API key and a separate restricted executor key.
- A GitHub token and webhook secret when you connect a real repository.

## 1. Set up the investigator

From the repository root, run the offline tests without credentials or Docker.

```bash
uv run examples/agents_api/apps/github_issues/test_github_issues.py
```

To run a live investigation with the API, prepare the environment file and
build the sandbox image from the same directory. Live runs incur API charges.

```bash
cp examples/agents_api/apps/github_issues/.env.example examples/agents_api/apps/github_issues/.env
docker build -t agent-api-sandbox:latest examples/agents_api/sandboxes/docker/application_managed
```

Set `OPENAI_API_KEY` and `OPENAI_EXECUTOR_API_KEY` in `examples/agents_api/apps/github_issues/.env`. Use keys with the same owner, organization, and project. Only the executor key enters the sandbox. It needs `api.agents.environments.connect` and IP restrictions that allow the sandbox's outbound network. You can also replace Docker with a compatible [sandbox provider](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted#sandbox-providers).

To create an executor key with the required permission, open [Agents > Environments > Keys](https://platform.openai.com/agents?tab=environments&environment_view=keys) and select **Create**.

Optionally, set `OPENAI_MODEL` or `AGENTS_SANDBOX_IMAGE` to override the
default model or Docker image.

## 2. Investigate the included issue

```bash
uv run examples/agents_api/apps/github_issues/main.py --issue
```

The sample repository contains a real failing shipping test. The agent should identify why express orders accidentally qualify for free shipping and explain the smallest safe fix.

## 3. Connect a real repository

Set `GITHUB_WEBHOOK_SECRET` and `GITHUB_TOKEN` in `examples/agents_api/apps/github_issues/.env`, then start the receiver. The token needs repository read access and permission to post issue comments; it also authenticates private repository clones without appearing in the Git command:

```bash
uv run examples/agents_api/apps/github_issues/main.py
```

Expose the application through your normal hosting provider. In your GitHub repository's webhook settings:

1. Set the payload URL to `https://your-app.example/webhooks/github`.
2. Select `application/json` and enter the same webhook secret.
3. Subscribe to **Issues** events.
4. Open an issue and wait for the agent's investigation comment.

The receiver verifies GitHub's signature and acknowledges the webhook before
the investigation runs. The agent is instructed to inspect without editing.
The application only posts a comment and never opens a pull request.

If checkout or investigation fails or is cancelled, wait for cleanup to finish,
then [redeliver the webhook](https://docs.github.com/en/webhooks/testing-and-troubleshooting-webhooks/redelivering-webhooks).
GitHub reuses the delivery ID. While the first attempt is still running, the
receiver returns `already_processed` for that ID.

Once the receiver starts posting, it keeps the ID even if the request fails.
If the request times out, check the issue before taking further action.
GitHub may already have saved the comment.

This example tracks IDs in memory for the lifetime of one process. For
deployment, use shared, persistent delivery state and a durable job queue.

## Follow the implementation

These excerpts follow [main.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/github_issues/main.py), [agent.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/github_issues/agent.py), and
[github.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/github_issues/github.py). Use the runnable application for complete webhook
verification, background processing, and cleanup.

### 1. Accept the webhook and check out the repository

Verify GitHub's signature and deduplicate `X-GitHub-Delivery` before scheduling
work. The receiver accepts `opened`, `edited`, and `reopened` actions on issues.
It reserves the delivery ID until the request and its background task finish.
If the response fails before the task starts, FastAPI still runs the request
cleanup and releases the ID.

The worker clones the repository into a temporary directory.

```python
import asyncio
import tempfile
from pathlib import Path

from examples.agents_api.apps.github_issues.agent import (
    finish_before_cancelling,
    investigate_issue,
)
from examples.agents_api.apps.github_issues.github import clone_repository

app_directory = Path("examples/agents_api/apps/github_issues").resolve()
with tempfile.TemporaryDirectory(dir=app_directory) as directory:
    workspace = Path(directory) / "repository"
    await finish_before_cancelling(
        asyncio.to_thread(clone_repository, event["repository"]["clone_url"], workspace)
    )
    result = await investigate_issue(event["issue"], workspace)
```

Cancelling an await does not stop a running thread. The application waits for
checkout or executor startup to finish before removing the workspace. This
also lets it remove a container that starts after cancellation.

`clone_repository` uses `GITHUB_TOKEN` for private repositories through the
subprocess environment, not a token embedded in the command or URL. Validate
repository access before processing untrusted issue content.

### 2. Create a session and attach the checkout

The checkout might already contain `investigation.md`. Inside
`investigate_issue`, choose an unused filename for each run. Keep the host
path for reading the report and give the agent the corresponding path under
`/workspace`. This leaves the repository's own notes available for inspection.

```python
from openai import AsyncOpenAI
from examples.agents_api.apps.github_issues.agent import WORKSPACE, new_report_path

report = new_report_path(workspace)
report_path = f"{WORKSPACE}/{report.name}"
client = AsyncOpenAI()
instructions = f"""\
Investigate the reported bug and inspect the repository.
Run relevant tests and identify the likely root cause.
Write {report_path} without modifying source files.
"""
session = await client.beta.agents.sessions.create(
    agent={
        "model": "gpt-6.2-sol",
        "instructions": instructions,
        "reasoning": {"effort": "high"},
    },
    environment={"type": "self_hosted", "workspace_directory": WORKSPACE},
)
```

The Docker executor mounts the checkout at `/workspace` with write access so
tests and the report can create files. Use a disposable clone because the
agent can write to the mounted directory. Docker can return before the
executor connects, so `wait_for_executor` allows up to 60 seconds for the
session to become idle while it requests an environment connection.

```python
from examples.agents_api.apps.github_issues.agent import start_executor, wait_for_executor

environment = session.environment
assert environment.type == "self_hosted"
container = await asyncio.to_thread(
    start_executor, workspace, environment.id, environment.remote_url,
)
await wait_for_executor(client, session.id)
```

The executor receives the restricted `OPENAI_EXECUTOR_API_KEY`; GitHub posting
credentials stay in the application.

### 3. Stream the investigation and read the report

Once the session is idle, send the issue title, body, and the same report path
used in the instructions. Wait for the turn to succeed before collecting the report.

```python
issue = event["issue"]
prompt = f"""\
Investigate issue #{issue['number']}: {issue['title']}

{issue.get('body', '')}

Run the relevant tests and write {report_path}.
"""
async with client.beta.agents.sessions.stream(session.id, input=prompt) as events:
    async for stream_event in events:
        if stream_event.type == "agent.session.turn.output_text.delta":
            print(stream_event.delta, end="", flush=True)
        elif stream_event.type in {
            "agent.session.failed", "agent.session.turn.failed", "error",
            "agent.session.expired", "agent.session.environment.expired",
            "agent.session.environment.failed",
            "agent.session.turn.cancelled",
        }:
            raise RuntimeError(f"Investigation did not finish: {stream_event.to_dict()}")
```

The `finally` block in `investigate_issue` removes the container and deletes the
session even if the turn fails. After a successful turn and cleanup, the
application calls `read_report` while the temporary checkout still exists.
It reads only the selected path and rejects missing or blank reports,
symbolic links, files with multiple hard links, and special files such as named pipes.
The filename prevents accidental reuse. Code running in the sandbox can still
write arbitrary text to the report, so treat its contents as untrusted.

```python
from examples.agents_api.apps.github_issues.agent import read_report

findings = read_report(report)
```

The included issue should lead to findings like these:

```text
Express shipping becomes free for orders over $100.
Reproduction: shipping_cost(125, express=True) returns 0; expected 15.
Cause: the free-shipping condition runs before the express-shipping check.
Suggested fix: check express shipping first, then apply the standard discount.
```

Check the actual test output in the report before accepting the diagnosis.

### 4. Return the findings to GitHub

Once `investigate_issue` returns the findings in memory, the temporary directory
context removes the checkout. The application then posts the report to the
issue's comments endpoint.

```python
from examples.agents_api.apps.github_issues.github import post_findings

await post_findings(issue, result["findings"])
```

`post_findings` sends credentials only to `https://api.github.com/` URLs.

To extend this into a fix agent, add a separate, explicit approval step before
applying changes or opening a pull request. This example only posts findings.

## Files

- [main.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/github_issues/main.py): Webhook handling and the included-issue entrypoint.
- [agent.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/github_issues/agent.py): Sandbox investigation and report collection.
- [github.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_api/apps/github_issues/github.py): Signature verification, repository cloning, and comments.
