# Application-managed macOS sandbox

The application creates an Agents API session with a `self_hosted`
environment, starts `codex exec-server` on the Mac, and adds MobileBuildMCP
as a stdio MCP server that the executor starts. The agent builds the iOS
project in `WORKSPACE` for an iOS Simulator, runs its tests, and reports the
results. The script then stops the executor and deletes the session.

## Prerequisites

On the Mac that runs the script:

- macOS 14.5 or later, Xcode 16 or later, and at least one iOS Simulator
  runtime ([MobileBuildMCP requirements](https://github.com/getsentry/MobileBuildMCP#requirements))
- Node.js 18 or later, so the executor can start MobileBuildMCP with `npx`
- The Codex CLI, installed as described in the
  [self-hosted sandboxes guide](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted):
  `npm install -g @openai/codex@alpha`
- [uv](https://docs.astral.sh/uv/)
- An iOS project (`.xcworkspace`, `.xcodeproj`, or `Package.swift`) on the
  Mac

## Run

Set `OPENAI_API_KEY` and a separate restricted `OPENAI_EXECUTOR_API_KEY`.
Use keys with the same owner, organization, and project. The script passes only
the executor key to `codex exec-server`, as `CODEX_API_KEY`.
From the Cookbook repository root:

```bash
export WORKSPACE=/absolute/path/to/your-ios-project
uv run examples/agents_api/sandboxes/macos/application_managed/main.py
```

Dependencies are declared inline. Optional environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `WORKSPACE` | Current directory | Project directory, used as the session's `workspace_directory` |
| `IOS_SCHEME` | Discovered by the agent | Scheme to build and test |
| `AGENT_MODEL` | `gpt-5.6-sol` | Model for the session agent |
| `MOBILEBUILDMCP_PACKAGE` | `mobilebuildmcp@2.7.1` | Pinned npm package that the executor starts over stdio |

The script allows ten minutes for the turn. It stops the executor and deletes
the session when the turn ends or fails, and exits with status 0 when the
session ends idle.

The executor runs directly on the Mac, not in a container. Commands the agent
runs have the same access as your macOS user, so use a separate user account or
a Mac that holds no other sensitive data. This is a local development example,
not a hardened sandbox.

To manage compute through OpenAI webhooks, use the
[webhook-managed examples](../../webhook_managed.md).

## References

- [Self-hosted sandboxes](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted)
- [MCP connections](https://developers.openai.com/api/docs/guides/agents-api/tools/mcp)
- [MobileBuildMCP](https://github.com/getsentry/MobileBuildMCP)
