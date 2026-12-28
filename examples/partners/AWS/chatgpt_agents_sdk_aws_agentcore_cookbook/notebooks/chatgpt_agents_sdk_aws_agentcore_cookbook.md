# Build a ChatGPT plugin with the OpenAI Agents SDK and Amazon Bedrock AgentCore

In this cookbook, you'll build a private flight assistant for a fictional airline and learn how to connect ChatGPT to an OpenAI Agents SDK workflow backed by Amazon Bedrock. The sample airline is called **Eliza Airlines**; its `ELZ` flights use sample data and cannot be booked, changed, or canceled.

By the end, you'll know how to:

- expose read-only tools to ChatGPT and validate their inputs and outputs;
- connect a private tool server through OpenAI Secure MCP Tunnel;
- run an Agents SDK workflow with a Bedrock model and display its results in a ChatGPT widget;
- check the integration locally, evaluate fresh agent responses, and verify where traces arrive.

The default path runs the agent on your workstation. You'll start with checks that need no cloud credentials, then choose whether to run the agent with Bedrock and connect it to ChatGPT. An existing Amazon Bedrock AgentCore Runtime is an optional hosting alternative; this example does not deploy one.

A joint cookbook by Eliza and OpenAI.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/runtime-agent/flight_demo.py).

```bash
cd examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/notebooks
uv run --project ../runtime-agent --python 3.12 --locked --extra dev python ../runtime-agent/flight_demo.py
```

The deterministic tools search DAL to MDW and check the status of the first match. Look for `get_live_status`, flight `ELZ1234` and the same travel date. No AWS or OpenAI credentials are needed.

The sample date defaults to 45 days from today in UTC. To repeat a check with the same date, set `COOKBOOK_DEMO_TRAVEL_DATE` to a future date in `YYYY-MM-DD` format. Here’s one run.

```json
{
  "provider": "agentcore-runtime",
  "executionMode": "local",
  "action": "get_live_status",
  "data": {
    "flight": {
      "flightNumber": "ELZ1234",
      "origin": "DAL",
      "destination": "MDW",
      "travelDate": "2027-02-11",
      "status": "ON_TIME",
      "summary": "Mock live status is on time."
    }
  }
}
```

## How the pieces fit together

**Model Context Protocol (MCP)** lets ChatGPT discover tools, call them with structured inputs, and receive structured results. The **MCP adapter** in this repository is the server that exposes our three flight tools. It checks the request, runs the agent, and validates the response before returning it to ChatGPT.

![Default request flow: ChatGPT sends a tool call through the hosted tunnel and local tunnel-client to the MCP adapter and local Agents SDK agent. The agent calls Amazon Bedrock and exports traces to AWS.](images/cookbook-boundaries.svg)

The arrows follow a tool request. The result returns along the same path, and the **widget**, a small HTML view inside ChatGPT, displays the validated result. In MCP, that result is carried in the `structuredContent` field. The widget does not call the flight backend itself.

The `tunnel-client` on your workstation opens an outbound HTTPS connection to OpenAI's hosted tunnel endpoint. That connection lets ChatGPT reach the adapter at `127.0.0.1:8787/mcp`. This address is **loopback**: it is reachable only on the same machine. You do not need a public MCP URL or an inbound firewall rule.

The **OpenAI Agents SDK** runs the Python workflow and its function tools. **Amazon Bedrock** supplies the model through an OpenAI-compatible endpoint. **AgentCore Observability** receives traces, which record the steps, timing, and errors in a run. A **span** records one operation within a trace, such as a model or tool call.

Two options build on the default path shown above:

- An existing **AgentCore Runtime**, AWS's managed agent hosting service, can run the workflow instead of your workstation. Its owner supplies the Runtime's **Amazon Resource Name (ARN)**, an AWS resource identifier, and an invoke-only role. The owner manages deployment, credentials, and operations.
- `COOKBOOK_TRACING_MODE=dual` adds OpenAI Traces alongside AWS observability. It requires a separate OpenAI Platform trace key. The default, `aws`, exports only to AWS.

Your Platform administrator must provision the hosted tunnel and associate it with your OpenAI organization and ChatGPT workspace. Follow the [README permission matrix](../README.md#enterprise-least-privilege-matrix) before any credentialed step. Your team also owns identity, secret delivery, hosting, and retention. The [architecture guide](../docs/openai-agentkit-cookbook.md#architecture-boundaries) covers those responsibilities in detail.

## Prerequisites

The local check uses Python 3.12 and uv. For the adapter and evaluation steps, install Node.js 26.x with npm.

## 1. Install the pinned dependencies

A **lockfile** records exact dependency versions. The repository includes `uv.lock` and both npm lockfiles so you can reproduce the tested environment. `uv sync --locked` and `npm ci` fail if a manifest disagrees with its lockfile.

To follow the optional Node.js steps, install the locked dependencies in both directories. Run these commands from the guide directory after the local flight check.

```bash
npm --prefix ../runtime-agent ci
npm --prefix ../mcp-adapter ci
```

## 2. Follow a request through the agent

A **schema** defines the fields and values a request or response accepts. [RuntimeRequest](../runtime-agent/schemas.py) validates the action and its arguments before any tool runs. For `search_flights`, it requires an origin, destination, and travel date.

In `flight_demo.py`, `check_flight` uses the flight number and origin from the first match for the status request. The Python request uses `flight_number`, while the serialized response uses `flightNumber`.

```python
from agent import run_deterministic
from demo_date import demo_travel_date
from schemas import RuntimeRequest

date = demo_travel_date()
search = RuntimeRequest(
    action="search_flights", origin="DAL", destination="MDW", travel_date=date
)
result = run_deterministic(search, execution_mode="local").model_dump(
    mode="json", by_alias=True
)
flights = result["data"]["flights"]
if not flights or any(f["travelDate"] != date for f in flights):
    raise ValueError("No matching flights for the demo date")
first = flights[0]
status = RuntimeRequest(
    action="get_live_status",
    flight_number=first["flightNumber"],
    origin=first["origin"],
    travel_date=date,
)
answer = run_deterministic(status, execution_mode="local").model_dump(
    mode="json", by_alias=True
)
print(answer["data"]["flight"]["status"])
```

This excerpt runs from `../runtime-agent` in its Python environment and prints `ON_TIME`. The script also checks that the status belongs to the selected flight and date before returning it.

[build_agent](../runtime-agent/agent.py) maps that action to a function tool, a Python function exposed to the model through the Agents SDK. It supplies only the tool for the requested action and tells the model to call it once. The core configuration in `agent.py` is:

```python
Agent(
    name="ChatGPT MCP flight cookbook agent",
    instructions="Call the selected read-only function tool exactly once and return its JSON.",
    model=model or os.environ.get(MODEL_ENV, DEFAULT_MODEL),
    output_type=AgentOutputSchema(dict, strict_json_schema=False),
    model_settings=ModelSettings(
        parallel_tool_calls=False,
        tool_choice=tool_choice,
    ),
    tools=tools,
    tool_use_behavior="stop_on_first_tool",
)
```

Here, `tools` contains the selected function and `tool_choice` is its name. `stop_on_first_tool` returns the tool's output without asking the model to rewrite it. During a real run, `build_bedrock_model()` supplies the Bedrock client and `Runner.run_sync()` executes this agent. The runner validates the returned JSON as a `RuntimeResponse`.

By default, `build_bedrock_model()` uses the Amazon Bedrock model ID `openai.gpt-oss-120b`. To select a different model, set `OPENAI_AGENTS_MODEL` in the runtime environment. If you pass a model directly to `build_agent()`, it uses that model.

Run the [developer checks](../README.md#developer-checks) for the agent and adapter. The local command calls the deterministic implementation directly. The production path uses the Agents SDK to select the tool and return its result.

## 3. Call the runtime HTTP interface locally

Add `--http` to the local flight command to start a temporary server on an available loopback port. The script checks `/ping` and posts a status request to `/invocations`. A response tagged `deployed` identifies the interface, even when the server runs on your workstation. The server stops at the end of the check.

```bash
uv run --project ../runtime-agent --python 3.12 --locked --extra dev python ../runtime-agent/flight_demo.py --http
```

After the JSON above, look for this line.

```text
Local HTTP check passed.
```

## 4. Check the MCP adapter and widget

The adapter exposes `search_flights`, `get_upcoming_status`, and `get_live_status` over **Streamable HTTP**, the MCP transport used to exchange messages over HTTP. Each tool accepts a defined input schema and returns an action-specific output schema. The tools are **idempotent**: repeating a call does not change the sample data.

The TypeScript tests exercise tool discovery, calls, response validation, and the AWS invocation code with a fake AWS sender. They also check the widget's versioned resource URI, content type (MIME type), and **Content Security Policy (CSP)**, which restricts the resources it can load. The widget uses `textContent` to display result text without treating it as HTML. These tests make no live AWS calls.

The [adapter](../mcp-adapter/server.ts) returns validated data as `structuredContent`. The [widget](../mcp-adapter/widget/flight-widget.ts) renders it when it receives `ui/notifications/tool-result`. Both `npm test` and `npm run build` bundle the widget into [the HTML template](../mcp-adapter/widget/flight-widget.html) and write `public/flight-widget.html` without external scripts.

```bash
npm --prefix ../mcp-adapter run typecheck
npm --prefix ../mcp-adapter test
npm --prefix ../mcp-adapter run build
```

## 5. Evaluate responses and verify traces

**Evaluation** checks whether an output meets expectations. **Tracing** records what happened during execution. This cookbook uses Promptfoo to score responses and AgentCore Observability to inspect runs; those are separate checks.

![Promptfoo scores fresh agent responses before release. AWS receives traces by default, with OpenAI Traces available in dual mode. An optional AWS evaluation path scores a dedicated Runtime's completed spans.](images/tracing-evaluation-paths.svg)

[Promptfoo](../runtime-agent/promptfooconfig.agent.ts) sends three flight scenarios through the local Agents SDK workflow, then checks each response's structure and expected behavior. **AWS Distro for OpenTelemetry (ADOT)** instruments the agent to record spans and export them to AWS. `COOKBOOK_TRACING_MODE=aws` is the default; `dual` also sends traces to OpenAI using a separate `OPENAI_TRACE_API_KEY`.

From the `notebooks` directory, validate the evaluation configuration and replay stored positive and negative examples through an echo provider. Neither command invokes an agent or requires credentials.

```bash
npm --prefix ../runtime-agent run eval:agent:validate
npm --prefix ../runtime-agent run eval:run
```

To evaluate fresh agent responses, configure the [local agent credentials](../README.md#standard-local-agent-path) in `../.env` and [sign in to AWS](../README.md#5-sign-in-to-aws-and-run-the-preflight). Set `AWS_PROFILE` in your shell if your account uses a named profile. Exported variables take precedence over values in the file. Leave the evaluation guard disabled in `../.env` and enable it only for this command. This step can incur model and telemetry charges. To run fewer cases, set `PROMPTFOO_AGENT_EVALUATION_CASE_IDS`.

```bash
RUN_PROMPTFOO_AGENT_EVALUATION=1 uv run --project ../runtime-agent --python 3.12 --locked --extra dev --env-file ../.env python ../runtime-agent/flight_demo.py --evaluate
```

The example passes only the required settings and credentials to the evaluation process and summarizes the new report. Reports stay in the ignored `runtime-agent/evals/results/` directory. Promptfoo sharing, telemetry, and remote generation are disabled.

A passing report does not confirm trace delivery. After building the adapter and configuring credentials, run one representative status request from `notebooks`. This command uses the selected local or hosted route and can incur AWS and model charges.

```bash
npm --prefix ../runtime-agent run --silent trace:run
```

Use `correlation_id` and `started_at` from that run with the [AWS trace checker](../README.md#generate-and-verify-one-trace). Allow time for ingestion. If the reported tracing mode is `unknown`, ask the Runtime owner to confirm the mode. In dual mode, also find the matching ID in OpenAI Traces. See the [trace verification instructions](../docs/tracing-and-publication.md#trace-verification-is-a-separate-step) for both tracing modes.

[AgentCore Evaluations](../docs/aws-evaluation.md) provides an optional AWS-native alternative. It invokes a dedicated non-production Runtime, waits for completed CloudWatch spans, and scores them with built-in evaluators. Those evaluators need prompt, response, and tool content, so the Runtime owner must approve and enable content capture there. Evaluation runs separately from ordinary ChatGPT requests.

## 6. Optionally invoke an existing AWS Runtime

Skip this step if you are following the default local path. For an existing Runtime, this step makes two real `InvokeAgentRuntime` calls through the AWS SDK: a DAL-to-MDW search, followed by a status check for the first result. It validates both responses and checks that the flight and date stay the same. Trace and session identifiers are omitted from this step's output.

Follow the [existing runtime setup](../docs/existing-agentcore-runtime.md) and configure `AWS_PROFILE`, `AGENTCORE_RUNTIME_AGENT_ARN` and `AGENTCORE_RUNTIME_REGION`. After building the adapter, run this command from `notebooks`. These AWS calls can incur charges.

```bash
uv run --project ../runtime-agent --python 3.12 --locked --extra dev --env-file ../.env python ../runtime-agent/flight_demo.py --live
```

## 7. Test the plugin connection in ChatGPT through Secure MCP Tunnel

Use the [README connection walkthrough](../README.md#7-connect-the-mcp-server-to-chatgpt) after the local checks pass. If you chose an existing Runtime, complete step 6 first.

1. Start the private MCP server with `npm start` from `mcp-adapter/`; it listens on `http://127.0.0.1:8787/mcp`.
2. Confirm that a Platform administrator created the hosted tunnel, associated it with the correct OpenAI organization and ChatGPT workspace, and gave you the complete tunnel ID and a runtime key with **Tunnels Read + Use**. Then configure an OpenAI `tunnel-client` profile with that tunnel ID and the loopback MCP URL.
3. Run `tunnel-client doctor --profile agentcore-cookbook --explain`, then `tunnel-client run --profile agentcore-cookbook`, and wait for `http://127.0.0.1:8080/readyz`.
4. Enable Developer mode under **Settings → Security and login** before opening [ChatGPT Plugins](https://chatgpt.com/plugins). If the setting or Plugins page is unavailable, ask the workspace administrator to check the workspace policy.
5. On the Plugins page, select the plus button, enter a user-facing name and description, then choose **Tunnel** under **Connection** and select or paste the complete tunnel ID.
6. Choose **No authentication**. The tunnel runtime key authenticates `tunnel-client` to the tunnel service; do not paste it into the plugin form. Create the plugin connection and wait for automatic tool discovery to list `search_flights`, `get_upcoming_status`, and `get_live_status`.
7. Add the plugin connection from the tools menu in a new conversation, then test search, upcoming-status, and live-status prompts.
8. Confirm booking requests cannot select a write tool.

The tunnel client opens the connection outbound. Keep the MCP server on loopback; do not publish port 8787 or add an inbound firewall rule. This step tests the connection in ChatGPT; it does not validate other OpenAI product surfaces.

A successful test gives you a working private plugin connection. Before a public release, your team still needs to arrange a public service endpoint and resolve operating and publishing ownership, licensing, privacy and security reviews, and any required submission approval. The repository's MIT License covers the code; it does not provide release approval. See [publication requirements](../docs/tracing-and-publication.md#private-testing-is-not-public-distribution).

## Conclusion

You have followed a flight request through validated MCP inputs, an Agents SDK workflow, and a widget that displays the result in ChatGPT. The example shows how a private tool server can use a Bedrock model while keeping credentials out of the widget.

The local checks validate the sample logic and integration contracts without cloud credentials. The optional live steps let you evaluate fresh agent responses, verify trace delivery, and test the private ChatGPT connection in your environment.

To adapt the example:

1. Replace the sample functions in [tools.py](../runtime-agent/tools.py) with read-only calls to an approved service, such as an inventory or order-status API.
2. Update the [Python schemas](../runtime-agent/schemas.py), [MCP tool registrations](../mcp-adapter/server.ts), [MCP response schemas](../mcp-adapter/schemas/flight.ts), and [widget](../mcp-adapter/widget/flight-widget.ts) together. Preserve strict validation, read-only annotations, and credential isolation.
3. Add representative successes, malformed inputs, and unsupported actions to the [evaluation fixtures](../runtime-agent/evals/fixtures/flight-status-results.jsonl). Run local checks before evaluating the real agent.
4. Configure your approved Bedrock model, tunnel, and tracing destinations. Your team can keep the agent local or supply an existing Runtime for hosted execution.

Stop the MCP server and tunnel client when you finish testing; see the [operating instructions](../README.md#10-everyday-operation). The [architecture guide](../docs/openai-agentkit-cookbook.md) and [AWS IAM guide](../docs/aws-iam.md) cover the hosting and access decisions for your own service.

## Contributors

This cookbook is a joint collaboration between OpenAI and Eliza.

- [Rohan Awasthi](https://www.linkedin.com/in/rohan-awasthi-4a5208233/) (Eliza)
- [Chuck Hernandez](https://www.linkedin.com/in/chuck-hernandez/) (Eliza)
- [Syed Ahmed](https://www.linkedin.com/in/syed-a-usanaemeaapeastwest/) (OpenAI)
- [Steven McAteer](https://www.linkedin.com/in/steven-mcateer/) (Eliza)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/notebooks/chatgpt_agents_sdk_aws_agentcore_cookbook.ipynb).
