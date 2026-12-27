# Agents SDK Deployment Manager

Run Agents SDK demo projects on your machine and inspect their
[traces](https://developers.openai.com/api/docs/guides/agents/integrations-observability#tracing)
in a browser.

## Prerequisites

- Python 3.12 or later and [uv](https://docs.astral.sh/uv/)
- Node.js 26 with npm
- Make and Bash
- `curl` for the optional background and health checks
- Docker, when using the default `local-docker` target

## Run the manager

From the repository root, run the following commands. You can open the
manager and run its tests without Docker or an OpenAI API key.

```bash
cd examples/agents_sdk/deployment_manager
make run
```

Open <http://127.0.0.1:8732>. On a fresh checkout, **Apps** shows
**No apps deployed**. Keep this terminal open while you use the manager. Press Ctrl+C
to stop it. If the port is busy, use `make run PORT=8733` and open
<http://127.0.0.1:8733>.

`make run` installs the versions in `package-lock.json` and `uv.lock`, checks
the TypeScript code, and builds the React UI with Vite. Flask serves the
built files in `dist/` and the API under `/api/` on the same port. Each full
build replaces `node_modules/`.

### Add a local app

Only import projects you trust. Deployed apps can run code on your machine
and use credentials from your environment. Check the
[app contract](#deployable-app-contract) and configure any credentials the
app needs, such as `OPENAI_API_KEY` for calls to the OpenAI API.

In a second terminal, from `examples/agents_sdk/deployment_manager`, replace
the example path with your project directory. This command builds and starts
the app in Docker. If you changed the manager port, pass the same `PORT` here.

```bash
make deploy PROJECT_PATH=/path/to/agents-sdk-app APP_PORT=8421
```

The manager checks for updates every four seconds. Select the app in
**Apps** for its overview, or choose **Traces**, **Logs**, or **System** in
its row. To switch between deployments in the global **Logs** view, use the
app selector. Select **Refresh logs** to fetch the latest output.

### Develop and test the UI

Run these commands from `examples/agents_sdk/deployment_manager` to check a
clean build and run both test suites without deploying an app. Installing
dependencies requires network access or a populated cache.

```bash
make build
npm test
uv run --locked python -m unittest discover -s tests -t . -v
```

After the first build, use `uv run --locked python -m app.main` to start
Flask with the existing assets. As you edit the UI, run `npm run build` in a
second terminal and reload the browser. Use `npm run typecheck` to check
types without rebuilding.

Start with [App.tsx](frontend/src/App.tsx) to see how the views fit together.
The [components](frontend/src/components/) render each view. The
[hooks](frontend/src/hooks/) manage data, polling, and navigation. The
[frontend tests](tests/) use the built-in Node.js test runner.

## Screenshots

### Deployments

![Local apps and their recent run activity](docs/screenshots/deployments.png)

### App details

![App overview with the latest run and project documentation](docs/screenshots/app-details.png)

### Traces

![Trace events and the selected event’s details](docs/screenshots/traces.png)

## Scope

- Import a local Agents SDK project.
- Inspect entry points, dependencies, environment variables, and sandbox usage.
- Create a local deployment record.
- Start and stop the app/orchestrator as a labeled Docker container by default.
- Generate or reuse an app-level Dockerfile for containerized deployment.
- Show deployment logs, traces, app events, and Docker container activity.
- Label sandbox containers with `agents-sdk.*` metadata so the manager can map a
  Docker container back to its deployment and run.

The default Docker target builds the app image and binds the app port to
localhost. When the manager detects a `SandboxAgent` and the sandbox backend
is `docker`, it also mounts the Docker socket. The following excerpt shows
the port binding and optional mount.

```bash
docker run -p 127.0.0.1:<app-port>:<app-port> -v /var/run/docker.sock:/var/run/docker.sock ...
```

The socket lets `SandboxAgent` create sandbox containers. It also gives the
app access to the host's Docker daemon.

The manager sets `AGENTS_SDK_MANAGER`, `AGENTS_SDK_PROJECT`,
`AGENTS_SDK_DEPLOYMENT_DATA_DIR`, and `AGENTS_SDK_MANAGER_TRACE_ENDPOINT` on the
app process. Trace capture is posted back to the manager and stored in the
manager-owned SQLite database.

## Deployable app contract

Prepare your app with the following files and behavior.

- `pyproject.toml` with `openai-agents` in the dependencies.
- `main.py` as the app entry point.
- `PORT` support for local startup.
- `uv run python main.py` starting the HTTP service when `PORT` is set.
- A `/health` readiness endpoint.

The generated Dockerfile installs runtime dependencies with `uv sync --no-dev`
and starts the app with `uv run --no-sync python main.py` by default. List
packages needed at startup in the app's runtime dependencies. The manager
preserves an existing Dockerfile.

Keep CLI-only smoke behavior behind explicit arguments or the no-`PORT` path so
the generated Dockerfile can start the service reliably.

### Startup and retries

Both targets wait up to 30 seconds after launch for `GET /health` on the
configured port to return an HTTP 2xx status. Return 503 while the app
initializes. The manager checks once more at the deadline. It does not
follow redirects. Docker builds have a separate 180-second timeout. The
deployment CLI allows six minutes for the entire Start request.

If startup fails, check the deployment error and logs. The manager stops
the local process group or removes the container after verifying its ID
and labels. Local processes have one second to exit after `SIGTERM` before
the manager sends `SIGKILL` to any remaining group members.

If Docker reports an error, use the deployment ID from the CLI to find
`state/deployments/<deployment-id>/` on the manager host. Check `build.log`
for a failed build. When the error message points to `run.log`, that file
contains output from the failed `docker run`. Otherwise it may still hold
output from a previous attempt. Review both files for sensitive details
before sharing them.

Older `orchestrator.log` files in that directory are available only on the host.
After an upgrade, restart a local process when you're ready to see new
output in **Logs**. The manager writes that output to `deployment.log`.

If cleanup fails, resolve the reported problem and use Stop before
retrying Start. The manager keeps the deployment record until cleanup
succeeds. Overlapping Start, Stop or Delete requests for the same port
return HTTP 409. Wait for the current operation to finish before retrying.

## Tracing

Tracing is captured locally through the manager's HTTP ingestion endpoint while
the Agents SDK still streams traces to the OpenAI Platform through its default
processor.

When the manager starts an app, it adds `runtime/trace_capture` to `PYTHONPATH`
and sets the following variables. The example uses the default manager port.

```text
AGENTS_SDK_MANAGER_TRACE_ENDPOINT=http://<manager-host>:8732/api/traces/ingest
AGENTS_SDK_DEPLOYMENT_ID=<deployment-id>
AGENTS_SDK_PROJECT_ID=<project-id>
```

For local-process deployments `<manager-host>` is `127.0.0.1`. For Docker
deployments it is `host.docker.internal` so the container can reach the manager
running on the host.

The runtime package uses `sitecustomize.py` to install a lightweight Agents SDK
trace processor inside the app process with `add_trace_processor()`. That adds a
second local destination without replacing the SDK's default OpenAI Platform
exporter. The local processor posts four kinds of trace records to the manager.

- `trace_start`
- `trace_end`
- `span_start`
- `span_end`

The manager stores traces in `state/traces.sqlite3`. The backend reads that
SQLite store in `app/timeline.py`, groups records by `trace_id`, derives the run
key from trace metadata (`expense_id`, `run_id`, or `session_id`), then falls
back to `group_id` and finally the `trace_id`. The UI uses those reconstructed
records for the Traces view, nested span list, event detail pane, trace deep
links via `?trace_id=...`, and JSON export.

This means local tracing keeps working without bind-mounting trace files into app
containers and without fetching spans from the OpenAI Platform dashboard API.

### Link to a run or a specific turn

Select a run in **Traces** and copy the URL to follow its most recently updated
turn. The `session_id` identifies the run within its deployment. To save a
specific turn, select an event in the captured trace and copy the URL. Its
`trace_id` and `event_id` keep that event selected as new turns arrive.

If the manager can't identify the requested run or trace, it leaves the
selection empty and disables **Export JSON** until you select a run.
If the trace exists but the linked event is missing, choose another event
in that trace. Review exported JSON before sharing it. Trace data can include
inputs, outputs, and tool arguments.

### Find runs with errors

Run cards and the activity chart show how many events recorded an error.
Select **Errors only** to show runs with at least one error. If the selected
run has no errors, the manager opens the most recent match. If no matches
remain after a refresh, turn off the filter to see all runs. Browser navigation
clears the filter so you can return to a run without errors.

The count doesn't change the run status. An agent that recovers from a failed
tool call still has an error. A traced run that stops on max turns or a guardrail
still sends `trace_end`, so it can show `completed` with an error.

## Other Make targets

Use `make start` to run the manager in the background. Run `make health` to
check the manager and `make logs` to follow its log. Use `make stop` only for
the background manager you started. Stopping the manager leaves deployed
apps running.

To run the app as a local process, use the following command instead of the
Docker deployment command. The app may still require Docker for its sandbox.

```bash
make deploy PROJECT_PATH=/path/to/agents-sdk-app APP_PORT=8421 TARGET=local-process
```
