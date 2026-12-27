# Run shell commands with the Agents API and NVIDIA OpenShell

Use a TypeScript CLI to ask an agent to write a file, check it in a second turn, and download it to your computer. Both turns share one [self-hosted environment](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted). OpenAI runs the model. You choose the container image and the filesystem and network policies for shell commands.

The app creates an Agents API session on the host and starts an NVIDIA OpenShell sandbox. Inside the sandbox, `codex exec-server` connects outbound to OpenAI to receive work and return results. The app listens for [session events](https://developers.openai.com/api/docs/guides/agents-api/sessions/events) and displays the agent’s text, commands, and exit codes.

![The host sends prompts to the Agents API and provisions the sandbox. The executor connects outbound to OpenAI and works in /workspace.](images/architecture.png)

## Install and test the CLI

Use Node.js 24 with npm. From the Cookbook repository root, install the locked dependencies, check the types, and run the offline tests.

```bash
cd examples/agents-api-openshell
npm ci --ignore-scripts --no-audit --no-fund
npm run typecheck
npm test
```

Installation needs access to your npm registry. `npm test` builds the CLI and simulates the API event stream and sandbox. Expect zero failures. The tests cover dropped connections, interrupted turns, unsafe downloads, and cleanup. They require no API keys, Docker, or OpenShell.

Stay in `examples/agents-api-openshell` for the remaining commands. Run `npm run build` if you change the TypeScript files after testing.

## Run the example

**Each live turn incurs API charges.** The app sends prompts and tool results to OpenAI. Commands and files in the sandbox can contain data from your prompts. Use synthetic data and a trusted gateway.

### 1. Prepare the gateway and image

Use a [supported host](https://docs.nvidia.com/openshell/v0.1.9/about/support-matrix) with Docker Engine or Docker Desktop 28 or later and an SSH client. The Linux kernel running the sandbox must support Landlock ABI 3 or later and the required seccomp operations. On Docker Desktop, these checks run inside the Linux VM.

Follow the [OpenShell installation instructions](https://docs.nvidia.com/openshell/v0.1.9/about/installation) with `OPENSHELL_VERSION=v0.1.9` to install the CLI and a local gateway. Select the [Docker driver](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/runtimes#docker-driver) and use the default OpenShell workspace. On Docker Desktop, enable host networking for the default supervisor configuration.

Check that `openshell status` reports **Connected** and version **0.1.9**. You need permission to create, inspect, list, and delete sandboxes, read logs, and transfer files.

```bash
openshell --version
openshell status
openshell sandbox list
```

Build the image on the same Docker engine the gateway uses. Keep the tag below so the app can find it locally.

```bash
docker build -t cookbook/agents-api-openshell:local .
```

The [Dockerfile](Dockerfile) copies the pinned Codex executable into the runtime image. The [entrypoint](entrypoint.sh) runs it as user 1000 and suppresses its standard output and error to keep registration details out of gateway logs. No API keys are needed at build time.

If you use a private npm registry, pass its configuration with `docker build --secret id=npmrc,src="$HOME/.npmrc" -t cookbook/agents-api-openshell:local .`. For networks that require an outbound proxy, configure the [gateway’s Docker proxy settings](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/gateways/configuration#docker) for the executor as well as the host’s proxy for Node.js.

### 2. Set two different keys

Use a project with access to the Agents API and `gpt-6-astra`. Both keys must belong to the same organization, project, and user or service account. Check that IP restrictions allow the sandbox’s outbound traffic. See [environment authentication](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted#authentication).

| Variable | Purpose | Permissions |
| --- | --- | --- |
| `OPENAI_API_KEY` | The host creates the session, sends prompts, and deletes the session. | `api.agents.read`, `api.agents.write`, and `api.responses.write` |
| `OPENAI_EXECUTOR_API_KEY` | The executor connects to the session’s environment. | Create an [environment key](https://platform.openai.com/agents?tab=environments&environment_view=keys) with `api.agents.environments.connect`. Set all other permissions to **None**. |

Enter the keys in Bash with command tracing off. The prompts keep the values out of shell history.

```bash
set +x
read -rsp 'Application key: ' OPENAI_API_KEY
printf '\n'
read -rsp 'Environment key: ' OPENAI_EXECUTOR_API_KEY
printf '\n'
export OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY
```

The app keeps the application key on the host and passes the environment key to OpenShell as `CODEX_API_KEY` through `--env-from`. **Code in the sandbox can read the environment key.** The app filters known keys and the connection URL from terminal output, but a command can encode or transform a secret. Treat logs, output, and downloads as untrusted.

### 3. Write and check a file across two turns

```bash
npm start
```

Save the session ID, sandbox name, and `cookbook-run` label printed at startup in case you need to clean up manually. Wait for `Executor connected` and the `you>` prompt. Enter the following request in the CLI.

```text
Write exactly "hello from OpenShell" followed by a newline to /workspace/outputs/hello.txt. Read the file and tell me what it contains.
```

Look for a shell command and `[command exit 0]`. When the prompt returns, ask a follow-up question.

```text
Count the lines in the file you just wrote.
```

Expect one line. Both turns use the same `/workspace`.

### 4. Download the file and quit

With a self-hosted executor, the runtime manages [files and artifacts](https://developers.openai.com/api/docs/guides/agents-api/environments/files). Use [OpenShell file transfer](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/sandboxes/overview#transfer-files) through the CLI **before you quit**.

```text
/download outputs/hello.txt
```

The app prints the path to `hello.txt` in a new private directory under `downloads/`. Open it as text. It should contain `hello from OpenShell` followed by one newline, 21 bytes in total.

Enter `/quit` to end the chat. The app attempts to delete both the sandbox and the API session. Your downloads, Docker image, and gateway remain on your computer.

| Command | Effect |
| --- | --- |
| `/status` | Show the session ID, sandbox name and label, executor connection, and turn state. |
| `/logs` | Show up to 60 lines of sandbox logs. |
| `/download <path>` | Copy a file or directory beneath `/workspace`. Use a relative path or a full workspace path. |
| `/quit` | Request cancellation of active work, clean up, and exit. |

Wait for the prompt before reading logs or downloading files. The app rejects `..` segments and checks the downloaded tree for links and special files. OpenShell can resolve a source symlink to a file inside the workspace before transfer. Inspect downloads before using them and avoid running downloaded code.

During a turn, press Ctrl+C once to request cancellation. Wait for `Turn cancelled` and the prompt to continue in the same sandbox. Press Ctrl+C again while cancellation is pending to quit. When the app is idle, Ctrl+C starts cleanup.

## Verify the network policy

The [policy](policy.yaml) requires Landlock and runs the executor with user and group IDs 1000. It grants write access to `/workspace` and read access to selected system and executor paths. OpenShell also supplies runtime paths such as `/tmp`.

The [network rules](https://docs.nvidia.com/openshell/v0.1.9/how-it-works/policies/network-rules) allow the Codex binary to register over HTTPS at `api.openai.com:443` and receive work over WebSocket at `codex-cloud-environments.chatgpt.com:443`. OpenShell can match a command’s ancestors when applying binary rules. With `tls: skip`, OpenShell relays encrypted traffic without inspecting the requests. Check the gateway’s global policy for additional permissions.

The optional [integration test](test/integration.test.ts) creates another session and sandbox, incurs model charges, and attempts a request to `https://example.com/`. If your policy allows that destination, the request can reach the public internet. Run the test only if that’s acceptable.

```bash
RUN_OPENAI_OPENSHELL_INTEGRATION=1 npm run test:integration
```

The test compares a unique file byte for byte, checks that the exact `curl` command failed, and requires a matching network denial in the OpenShell audit log. A network outage alone can’t pass the test. It also checks cleanup. Without the flag, the test reports a skip.

## Troubleshoot the session

[Session management](src/session.ts) opens the event stream **before** starting the sandbox. The app accepts input once provisioning succeeds and the executor connects. Each prompt has an idempotency key. The [event handler](src/events.ts) tracks the root turn separately from subagents. The [CLI](src/cli.ts) waits for the matching turn outcome and a subsequent idle event before offering the next prompt.

| Symptom | What to check |
| --- | --- |
| The sandbox fails to start | Check `openshell status`, the local image tag, and the Docker driver. The CLI allows 45 seconds without provisioning progress and stops the create command after 55 seconds. |
| Registration exceeds 75 seconds | Check the project, environment key permissions, IP restrictions, and access to both OpenAI endpoints. |
| The executor disconnects | The app waits up to 30 seconds for it to reconnect. Check gateway logs and the sandbox phase. |
| A turn exceeds 180 seconds or the API event stream closes | The app ends the chat and attempts cleanup. Start a new session after resolving the cause. The app cannot replay missed events. |
| Deletion is unconfirmed | The [OpenShell wrapper](src/openshell.ts) checks the run label before deletion and polls for removal. Verify the sandbox and API session independently. |

### Clean up an interrupted run

If the process was killed or cleanup failed, replace the placeholders below with the identifiers you saved. First, look up the sandbox by its run label.

```bash
openshell sandbox list --selector cookbook-run=YOUR_RUN_ID
```

Only if the result matches your sandbox name, request deletion. OpenShell can accept deletion before cleanup finishes. Repeat the list command to verify the entry disappears.

```bash
openshell sandbox delete YOUR_SANDBOX_NAME
openshell sandbox list --selector cookbook-run=YOUR_RUN_ID
```

For a remaining API session, run the following command with the application key still exported. If the API reports active execution, add `--cancel` immediately after the session ID. Wait for cancellation, then retry without `--cancel`.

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

When you finish, clear both keys from your shell.

```bash
unset OPENAI_API_KEY OPENAI_EXECUTOR_API_KEY
```

## Maintenance

This example is a candidate for ongoing maintenance. Recheck the offline and live tests when changing the model, OpenAI SDK, Codex executor, or OpenShell version. See the [sample catalog](../../.github/sample-catalog.json) for ownership and review status.
