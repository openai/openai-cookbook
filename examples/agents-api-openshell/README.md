# Run shell commands with the Agents API and NVIDIA OpenShell

OpenAI runs the agent. You choose where its shell commands run and where it writes files. In this example, the agent writes `hello.txt` in a [self-hosted sandbox](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted) on the first turn. It can reopen the file on the second turn because both share the same `/workspace` in NVIDIA OpenShell.

![The CLI starts the OpenShell sandbox and sends prompts to the Agents API. The executor connects to OpenAI from inside the sandbox. You can download files from /workspace to your computer.](images/architecture.svg)

The TypeScript CLI on your computer creates the Agents API session, starts the sandbox, and sends prompts to OpenAI. Inside the sandbox, `codex exec-server` connects outbound to OpenAI to receive commands and return results, which can include file contents.

## Install and test the CLI

With Node.js 24 and access to your npm registry, run these commands from the Cookbook repository root:

```bash
cd examples/agents-api-openshell
npm ci --ignore-scripts --no-audit --no-fund
npm run typecheck
npm test
```

`npm test` builds the CLI and simulates the API stream and sandbox. The offline tests cover disconnects, interrupted turns, unsafe downloads, and cleanup. They need no API keys, Docker, or OpenShell. Expect zero failures.

Stay in `examples/agents-api-openshell`. If you edit the TypeScript files, run `npm run build`.

## Run the example

**Each live turn incurs API charges.** Use a trusted gateway and synthetic data. Prompts can appear in commands, files, and tool results.

### 1. Set up the gateway

Use a [supported host](https://docs.nvidia.com/openshell/v0.1.9/about/support-matrix) with an SSH client and Docker Desktop or Docker Engine 28.0 or later. The sandbox’s Linux kernel must support Landlock ABI 3 or later and the required seccomp operations. On Docker Desktop, these requirements apply to the Linux VM.

[Install the OpenShell CLI and a local gateway](https://docs.nvidia.com/openshell/v0.1.9/about/installation) with `OPENSHELL_VERSION=v0.1.9`. Choose the [Docker driver](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/runtimes#docker-driver) and default OpenShell workspace. On Docker Desktop, enable host networking for the default supervisor configuration.

```bash
openshell --version
openshell status
openshell sandbox list
```

Check for **Connected** and version **0.1.9** in `openshell status`. You need permission to create, inspect, list, and delete sandboxes, read logs, and transfer files.

`openshell gateway list` shows saved gateways, even when they’re stopped. If `openshell status` reports `Connection refused` for a local gateway on macOS, start Docker Desktop first.

- If Homebrew manages the gateway, run `brew services restart openshell`.
- If you run the gateway manually, start `openshell-gateway` in a separate terminal and leave it open.

Retry `openshell status` and wait for **Connected** before continuing.

Before entering credentials, check for an active [global policy](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/policies/overview#global-policy). It replaces the sandbox’s [`policy.yaml`](policy.yaml) and may allow or block different destinations. The executor needs two connections:

- HTTPS to `api.openai.com:443` for registration.
- WebSocket to `codex-cloud-environments.chatgpt.com:443` to receive work.

### 2. Build the executor image

Use the gateway’s Docker engine and this exact local tag:

```bash
docker build -t cookbook/agents-api-openshell:local .
```

For a private npm registry, use `docker build --secret id=npmrc,src="$HOME/.npmrc" -t cookbook/agents-api-openshell:local .` instead. If you need an outbound proxy, configure both Node.js on the host and [Docker on the gateway](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/gateways/configuration#docker).

The [Dockerfile](Dockerfile) installs the pinned Codex binary without OpenAI keys. The [entrypoint](entrypoint.sh) redirects stdout and stderr to keep registration details out of gateway logs.

### 3. Set two distinct keys

Choose a project with access to the Agents API and `gpt-6-astra`. Check that IP restrictions allow the sandbox’s outbound traffic. Both keys must share the same organization, project, and user or service account. See [environment authentication](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted#authentication).

1. **Application key (`OPENAI_API_KEY`).** The host uses this key to create and delete sessions and send prompts. In your project’s **API keys** settings, choose **Restricted** and grant only `api.agents.read`, `api.agents.write`, and `api.responses.write`.
2. **Environment key (`OPENAI_EXECUTOR_API_KEY`).** The executor needs an environment key, not a standard API key. In the [OpenAI dashboard](https://platform.openai.com/agents?tab=environments&environment_view=keys), go to **Agents → Environments → Keys → Create → Self-hosted**. Grant only `api.agents.environments.connect` and set all other permissions to **None**.

The application key stays on the host. The CLI passes the environment key to OpenShell as `CODEX_API_KEY` via `--env-from`. **Sandbox code can read this key.** The CLI redacts known keys and the connection URL from terminal output but can miss encoded secrets. Treat logs, output, and downloads as untrusted.

In Bash, turn off tracing and enter the keys at the prompts to keep them out of shell history:

```bash
set +x
read -rsp 'Application key: ' OPENAI_API_KEY
printf '\n'
read -rsp 'Environment key: ' OPENAI_EXECUTOR_API_KEY
printf '\n'
export OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY
```

### 4. Write and check `hello.txt`

```bash
npm start
```

For recovery, save the session ID, sandbox name, and `cookbook-run` label printed at startup. After `Executor connected`, enter this at `you>`:

```text
Write exactly "hello from OpenShell" followed by a newline to /workspace/outputs/hello.txt. Read the file and tell me what it contains.
```

The CLI displays text, commands, and exit codes from [session events](https://developers.openai.com/api/docs/guides/agents-api/sessions/events). Look for the write command and `[command exit 0]`. At the next prompt, ask:

```text
Count the lines in the file you just wrote.
```

Expect one line. The agent could infer that from your first prompt, so look for a command that reads `hello.txt` again.

### 5. Download before quitting

Your runtime manages the sandbox’s [files and artifacts](https://developers.openai.com/api/docs/guides/agents-api/environments/files). At `you>`, use [OpenShell file transfer](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#transfer-files) to copy the file to your computer:

```text
/download outputs/hello.txt
```

The CLI prints the file’s path in a new private directory under `downloads/`. Open `hello.txt` as text. Expect `hello from OpenShell` followed by one newline (21 bytes total).

`/quit` tries to delete the sandbox and session, leaving your downloads, image, and gateway intact. If cleanup fails, [finish it manually](#clean-up-an-interrupted-run). After testing, [clear both keys](#clear-your-keys).

## Test the network policy (optional)

The sample policy requires Landlock, runs the executor as user and group `1000`, and grants write access to `/workspace` and read access to selected system and executor paths. OpenShell supplies runtime paths such as `/tmp`.

The [network rules](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/policies/network-rules) allow Codex to reach the two OpenAI endpoints. OpenShell can match a command’s ancestors against the binary rule. With `tls: skip`, it relays encrypted traffic without inspecting requests.

The [integration test](test/integration.test.ts) creates another session and sandbox and **incurs model charges**. If the policy permits, the test’s request to `https://example.com/` can reach the public internet. Run it only if that’s acceptable.

```bash
RUN_OPENAI_OPENSHELL_INTEGRATION=1 npm run test:integration
```

An outage can make `curl` fail. The test requires both a nonzero exit from the exact `curl` command and a matching denial in the OpenShell audit log. It also compares a unique file byte for byte after download and verifies cleanup. Without the flag, the test reports a skip.

## CLI commands

| Command | Effect |
| --- | --- |
| `/status` | Show the session ID, sandbox name and label, executor connection, and turn state. |
| `/logs` | Show up to 60 lines of sandbox logs. |
| `/download <path>` | Copy a file or directory under `/workspace` by relative or absolute path. |
| `/quit` | Request cancellation, clean up, and exit. |

Wait for `you>` before reading logs or downloading. The CLI rejects `..` segments and checks downloads for links and special files. OpenShell may resolve a source symlink to a file inside the workspace before transfer. Inspect downloads and avoid running downloaded code.

Press Ctrl+C once during a turn to request cancellation. Wait for `Turn cancelled` and the prompt to resume in the same sandbox. Ctrl+C while idle or awaiting cancellation starts cleanup and exits.

## Troubleshooting

The [session code](src/session.ts) opens the event stream before starting the sandbox and gives each prompt an idempotency key. The [CLI](src/cli.ts) waits for the sandbox to start and the executor to connect before accepting input. On each turn, the [event handler](src/events.ts) ignores subagent outcomes. The prompt returns after the root turn ends and the session reports idle.

| Symptom | What to check |
| --- | --- |
| Sandbox startup fails | Check `openshell status`, the image tag, and the Docker driver. The CLI allows 45 seconds without progress and stops the create command after 55 seconds. |
| Registration exceeds 75 seconds | Check the project, environment key permissions, IP restrictions, and both OpenAI endpoints. |
| Executor disconnects | Check gateway logs and sandbox phase. The CLI waits up to 30 seconds for reconnection. |
| Turn exceeds 180 seconds or event stream closes | The CLI ends the chat and attempts cleanup. It can’t replay missed events. Resolve the cause and start a new session. |
| Deletion unconfirmed | The [OpenShell wrapper](src/openshell.ts) checks the run label before deletion and polls for removal. Verify the sandbox and session separately. |

### Clean up an interrupted run

If the process stopped unexpectedly or cleanup failed, substitute the saved identifiers. Find the sandbox by label:

```bash
openshell sandbox list --selector cookbook-run=YOUR_RUN_ID
```

Delete only if the name matches. Deletion can take time, so repeat the list command until the entry disappears.

```bash
openshell sandbox delete YOUR_SANDBOX_NAME
openshell sandbox list --selector cookbook-run=YOUR_RUN_ID
```

To delete a remaining API session, keep the application key exported. If the API reports active execution, add `--cancel` immediately after the session ID. Wait for cancellation, then retry without `--cancel`.

```bash
node --input-type=module - YOUR_SESSION_ID <<'JS'
import OpenAI from "openai";

const client = new OpenAI({ baseURL: "https://api.openai.com/v1", logLevel: "off" });
const sessions = client.beta.agents.sessions;
const id = process.argv[2];
if (process.argv[3] === "--cancel") {
  await sessions.events.create(id, { events: [{ type: "agent.session.input.cancel" }] });
  console.log("Cancellation requested");
} else {
  const result = await sessions.delete(id);
  console.log(result.deleted ? "Session deleted" : "Check session status");
}
JS
```

## Clear your keys

After cleanup, run:

```bash
unset OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY
```

## Maintenance

This example is a candidate for ongoing maintenance. Rerun offline and live tests after changing the model, OpenAI SDK, Codex executor, or OpenShell version. The [sample catalog](../../.github/sample-catalog.json) lists ownership and review status.
