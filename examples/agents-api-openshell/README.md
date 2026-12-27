# Run shell commands with the Agents API and NVIDIA OpenShell

Ask an agent to write a file, check it in a second turn, and download it to your computer. This TypeScript app keeps one [self-hosted environment](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted) for the conversation. OpenAI runs the model. You control where shell commands run, which files they can change, and which network destinations they can reach.

The host app creates the API session and starts an NVIDIA OpenShell sandbox. Inside the sandbox, `codex exec-server` connects back to OpenAI to receive work. The host listens for [session events](https://developers.openai.com/api/docs/guides/agents-api/sessions/events) and displays the agent’s text, commands, and exit codes.

![The host app sends prompts to the Agents API and starts the sandbox. The executor connects outbound to OpenAI and works in /workspace.](images/architecture.png)

## Check the app offline

Use Node.js 24 with npm. From the Cookbook repository root, install the locked dependencies and run the checks.

```bash
cd examples/agents-api-openshell
npm ci --ignore-scripts --no-audit --no-fund
npm run typecheck
npm test
```

Installation needs access to your npm registry. The tests compile the app and use a simulated API stream and sandbox. They require no keys, Docker, or OpenShell. Expect zero failures, including tests for a dropped executor connection, an interrupted turn, and a download containing a link.

## Run the example

**Each live turn incurs API charges.** The app sends prompts and tool results to OpenAI. It creates an API session and a local sandbox. Use synthetic data and a trusted gateway. Download files you want to keep before you enter `/quit`. The app then tries to delete both resources. Local downloads and the Docker image remain on your computer.

### 1. Prepare the gateway and image

Use a [supported host](https://docs.nvidia.com/openshell/v0.1.9/about/support-matrix) with Docker Engine or Docker Desktop 28 or later, an SSH client, and [OpenShell 0.1.9](https://docs.nvidia.com/openshell/v0.1.9/about/installation). The Linux kernel running the sandbox needs Landlock ABI 3 or later enabled. On Docker Desktop, this is the kernel in the Docker VM.

Configure a local gateway with the [Docker driver](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/runtimes#docker-driver). Use the same Docker engine to build the image and run the sandbox. You need permission to create, inspect, list, and delete sandboxes, read logs, and transfer files.

Stay in `examples/agents-api-openshell` for the remaining commands. Confirm the gateway is reachable, then build the image with the tag the app expects.

```bash
openshell status
docker build -t cookbook/agents-api-openshell:local .
```

The [Dockerfile](Dockerfile) installs a pinned Codex executor and copies its native binary into the runtime image. The [entrypoint](entrypoint.sh) starts the executor as user 1000 and suppresses its standard output and error streams. The image contains no API keys.

### 2. Set two different keys

Use an OpenAI project with access to the Agents API and `gpt-6-astra`. Both keys must belong to the same organization, project, and owner. See [environment authentication](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted#authentication).

| Variable | Purpose | Permissions |
| --- | --- | --- |
| `OPENAI_API_KEY` | The host creates the session, sends prompts, and deletes the session. | `api.agents.read`, `api.agents.write`, and `api.responses.write` |
| `OPENAI_EXECUTOR_API_KEY` | The executor connects to the session’s environment. | Create an [environment key](https://platform.openai.com/agents?tab=environments&environment_view=keys) and set all other permissions to **None**. |

Enter the keys in Bash with command tracing off. The prompts keep the values out of shell history.

```bash
set +x
read -rsp 'Application key: ' OPENAI_API_KEY
printf '\n'
read -rsp 'Environment key: ' OPENAI_EXECUTOR_API_KEY
printf '\n'
export OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY
```

The app keeps the application key on the host. It passes the environment key to OpenShell as `CODEX_API_KEY`. **Code in the sandbox can read that key.** The app filters known keys and the connection URL from terminal output, but a command can encode or transform a secret. Treat logs, output, and downloads as untrusted.

### 3. Create and check a file

`npm test` built the app in the offline step. If you skipped that step after installing dependencies, run `npm run build` first.

```bash
npm start
```

Save the session ID and sandbox name printed at startup. Wait for `Executor connected` and the `you>` prompt, then enter the following request.

```text
Write exactly "hello from OpenShell" followed by a newline to /workspace/outputs/hello.txt. Read the file and tell me what it contains.
```

When the prompt returns, ask a follow-up question.

```text
Count the lines in the file you just wrote.
```

Expect one line. Both turns use the same `/workspace`. To keep the file, enter the following command at the prompt.

```text
/download outputs/hello.txt
```

The app prints the path to `hello.txt` in a new private directory under `downloads/`. Open it as text and check that it contains `hello from OpenShell`. With a self-hosted executor, the runtime manages [files and artifacts](https://developers.openai.com/api/docs/guides/agents-api/environments/files). The app uses [OpenShell file transfer](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#transfer-files) to copy them to the host.

### 4. Inspect the session and quit

| Command | Effect |
| --- | --- |
| `/status` | Show the session ID, sandbox name, executor connection, and turn state. |
| `/logs` | Show up to 60 lines of sandbox logs. |
| `/download <path>` | Copy a file or directory beneath `/workspace`. Use a relative path or a full workspace path. |
| `/quit` | Request cancellation of active work, delete the sandbox and session, and exit. |

Wait for the prompt before reading logs or downloading files. The app rejects `..` segments and checks the downloaded tree for links and special files. OpenShell can resolve a source alias within the workspace. Inspect files before using them and avoid running downloaded code.

During a turn, press Ctrl+C once to request cancellation. Press it again while cancellation is pending to quit. When the app is idle, Ctrl+C starts cleanup.

## How the app handles failures

[Session management](src/session.ts) opens the event stream **before** it starts the sandbox. The app accepts input once provisioning succeeds and the executor is connected. It sends each prompt with an idempotency key. The [event handler](src/events.ts) ignores subagent completion when deciding whether the root turn has finished. The [terminal](src/cli.ts) waits for the root outcome and a subsequent idle event before offering the next prompt.

| Symptom | What to check |
| --- | --- |
| Registration takes more than 75 seconds | Check the project and key permissions, local image tag, gateway status, and allowed endpoints. |
| The executor disconnects | The app waits up to 30 seconds for it to reconnect. Check gateway logs and the sandbox phase. |
| A turn exceeds 180 seconds or the API event stream closes | The app ends the chat and attempts cleanup. Start a new session after resolving the cause. The app cannot replay missed events. |
| Deletion is unconfirmed | The [OpenShell wrapper](src/openshell.ts) checks the sandbox’s unique label after requesting deletion. Check the gateway and API independently. |

If the process was killed or cleanup failed, use the identifiers you saved. Replace the sample names below with **your own run’s** sandbox name and session ID. Check `openshell sandbox list` first. If the sandbox is still present, delete it and verify it disappears.

```bash
openshell sandbox delete YOUR_SANDBOX_NAME
openshell sandbox list
```

For a remaining API session, run the following command with the application key still exported. If the API reports active execution, add `--cancel` immediately after the session ID to request cancellation. Wait for the turn to stop, then run the command again without `--cancel`.

```bash
node --input-type=module - YOUR_SESSION_ID <<'JS'
import OpenAI from "openai";

const client = new OpenAI({ baseURL: "https://api.openai.com/v1" });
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

## Verify the network policy

The [policy](policy.yaml) requires Landlock and runs the executor with user and group IDs 1000. It grants write access to `/workspace` and read access to selected system and executor paths. OpenShell also provides runtime paths such as `/tmp`.

The [network rules](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/policies/network-rules) allow the executor and its descendants to reach `api.openai.com:443` and `codex-cloud-environments.chatgpt.com:443`. With `tls: skip`, OpenShell relays encrypted traffic without inspecting the requests. Check the gateway’s global policy for additional permissions.

The optional [integration test](test/integration.test.ts) creates another session and sandbox, incurs model charges, and attempts a request to `https://example.com/`. If your policy allows that destination, the request can reach the public internet. Run the test only if that’s acceptable.

```bash
RUN_OPENAI_OPENSHELL_INTEGRATION=1 npm run test:integration
```

The test verifies a unique file byte for byte, checks for a failed request and a matching denial in the sandbox logs, and checks cleanup. Without the flag, the test reports a skip.

When you finish, clear the keys from your shell.

```bash
unset OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY
```

## Maintenance

This example is a candidate for ongoing maintenance. Recheck the offline and live tests when changing the model, OpenAI SDK, Codex executor, or OpenShell version. See the [sample catalog](../../.github/sample-catalog.json) for ownership and review status.
