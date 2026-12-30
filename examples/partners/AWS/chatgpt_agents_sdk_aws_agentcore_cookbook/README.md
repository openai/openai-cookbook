# Build a ChatGPT plugin with the OpenAI Agents SDK and Amazon Bedrock AgentCore

In this cookbook, you'll build a private flight assistant for a fictional airline and learn how to connect ChatGPT to an OpenAI Agents SDK workflow backed by Amazon Bedrock. The sample airline is called **Eliza Airlines**; its `ELZ` flights use sample data and cannot be booked, changed, or canceled.

By the end, you'll know how to:

- expose read-only tools to ChatGPT and validate their inputs and outputs;
- connect a private tool server through OpenAI Secure MCP Tunnel;
- run an Agents SDK workflow with a Bedrock model and display its results in a ChatGPT widget;
- check the integration locally, evaluate fresh agent responses, and verify where traces arrive.

The default path runs the agent on your workstation. You'll start with checks that need no cloud credentials, then choose whether to run the agent with Bedrock and connect it to ChatGPT. An existing Amazon Bedrock AgentCore Runtime is an optional hosting alternative; this example does not deploy one.

A joint cookbook by Eliza and OpenAI.

For a quick local check, follow the walkthrough below. For AWS permissions, installation, and troubleshooting, jump to the [setup and operations reference](#setup-and-operations-reference).

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the root of your Cookbook checkout, change into the AgentCore project’s `notebooks` directory and run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/runtime-agent/flight_demo.py).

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

![Default request flow: ChatGPT sends a tool call through the hosted tunnel and local tunnel-client to the MCP adapter and local Agents SDK agent. The agent calls Amazon Bedrock and exports traces to AWS.](./notebooks/images/cookbook-boundaries.svg)

The arrows follow a tool request. The result returns along the same path, and the **widget**, a small HTML view inside ChatGPT, displays the validated result. In MCP, that result is carried in the `structuredContent` field. The widget does not call the flight backend itself.

The `tunnel-client` on your workstation opens an outbound HTTPS connection to OpenAI's hosted tunnel endpoint. That connection lets ChatGPT reach the adapter at `127.0.0.1:8787/mcp`. This address is **loopback**: it is reachable only on the same machine. You do not need a public MCP URL or an inbound firewall rule.

The **OpenAI Agents SDK** runs the Python workflow and its function tools. **Amazon Bedrock** supplies the model through an OpenAI-compatible endpoint. **AgentCore Observability** receives traces, which record the steps, timing, and errors in a run. A **span** records one operation within a trace, such as a model or tool call.

Two options build on the default path shown above:

- An existing **AgentCore Runtime**, AWS's managed agent hosting service, can run the workflow instead of your workstation. Its owner supplies the Runtime's **Amazon Resource Name (ARN)**, an AWS resource identifier, and an invoke-only role. The owner manages deployment, credentials, and operations.
- `COOKBOOK_TRACING_MODE=dual` adds OpenAI Traces alongside AWS observability. It requires a separate OpenAI Platform trace key. The default, `aws`, exports only to AWS.

Your Platform administrator must provision the hosted tunnel and associate it with your OpenAI organization and ChatGPT workspace. Follow the [permission matrix](#enterprise-least-privilege-matrix) before any credentialed step. Your team also owns identity, secret delivery, hosting, and retention. The [architecture guide](docs/openai-agentkit-cookbook.md#architecture-boundaries) covers those responsibilities in detail.

## Prerequisites

The local check uses Python 3.12 and uv. For the adapter and evaluation steps, install Node.js 26.x with npm.

## 1. Install the pinned dependencies

A **lockfile** records exact dependency versions so you can reproduce the tested environment. `uv sync --locked` and `npm ci` fail if a manifest disagrees with its lockfile.

For the optional Node.js steps, stay in `notebooks` after the local flight check. Install the dependencies for the runtime and MCP adapter.

```bash
npm --prefix ../runtime-agent ci
npm --prefix ../mcp-adapter ci
```

## 2. Follow a request through the agent

A **schema** defines the fields and values a request or response accepts. [RuntimeRequest](runtime-agent/schemas.py) validates the action and its arguments before any tool runs. For `search_flights`, it requires an origin, destination, and travel date.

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

[build_agent](runtime-agent/agent.py) maps that action to a function tool, a Python function exposed to the model through the Agents SDK. It supplies only the tool for the requested action and tells the model to call it once. The core configuration in `agent.py` is:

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

The local command calls the deterministic implementation directly. The production path uses the Agents SDK to select the tool and return its result.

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

The [adapter](mcp-adapter/server.ts) returns validated data as `structuredContent`. The [widget](mcp-adapter/widget/flight-widget.ts) renders it when it receives `ui/notifications/tool-result`. Both `npm test` and `npm run build` bundle the widget into [the HTML template](./mcp-adapter/widget/flight-widget.html) and write `public/flight-widget.html` without external scripts.

```bash
npm --prefix ../mcp-adapter run typecheck
npm --prefix ../mcp-adapter test
npm --prefix ../mcp-adapter run build
```

## 5. Evaluate responses and verify traces

**Evaluation** checks whether an output meets expectations. **Tracing** records what happened during execution. This cookbook uses Promptfoo to score responses and AgentCore Observability to inspect runs; those are separate checks.

![Promptfoo scores fresh agent responses before release. AWS receives traces by default, with OpenAI Traces available in dual mode. An optional AWS evaluation path scores a dedicated Runtime's completed spans.](./notebooks/images/tracing-evaluation-paths.svg)

[Promptfoo](runtime-agent/promptfooconfig.agent.ts) sends three flight scenarios through the local Agents SDK workflow, then checks each response's structure and expected behavior. **AWS Distro for OpenTelemetry (ADOT)** instruments the agent to record spans and export them to AWS. `COOKBOOK_TRACING_MODE=aws` is the default; `dual` also sends traces to OpenAI using a separate `OPENAI_TRACE_API_KEY`.

From the `notebooks` directory, validate the evaluation configuration and replay stored positive and negative examples through an echo provider. Neither command invokes an agent or requires credentials.

```bash
npm --prefix ../runtime-agent run eval:agent:validate
npm --prefix ../runtime-agent run eval:run
```

**You can stop here for an offline run.** For a full local test suite, see the [developer checks](#developer-checks).

To continue with live calls, run `cd ..` to reach the project root. Follow the [setup and operations reference](#setup-and-operations-reference) through the [AWS preflight](#5-sign-in-to-aws-and-run-the-preflight). After the preflight, return to `notebooks` in the same shell before running any smoke tests.

### Evaluate fresh responses from the local agent

Skip this evaluation if you only have access to an existing Runtime. Choose either the Python command below or the [npm alternative](#recommended-promptfoo-actual-agent-evaluation) in the reference. Both run the same evaluation. Each run can incur model and telemetry charges.

Leave the evaluation guard disabled in `../.env` and enable it only for this command. By default it runs all three cases. For a single case, use the filtered npm command in the reference. Exported variables take precedence over values in the file.

```bash
RUN_PROMPTFOO_AGENT_EVALUATION=1 uv run --project ../runtime-agent --python 3.12 --locked --extra dev --env-file ../.env python ../runtime-agent/flight_demo.py --evaluate
```

The example passes only the required settings and credentials to the evaluation process and summarizes the new report. Reports stay in the ignored `runtime-agent/evals/results/` directory. Promptfoo sharing, telemetry, and remote generation are disabled.

### Send one request to check tracing

A passing report does not confirm trace delivery. If you are in the project root, run `cd notebooks` first. With the adapter built and credentials configured, run one representative status request from `notebooks`. This command uses the selected local or hosted route and can incur AWS and model charges.

```bash
npm --prefix ../runtime-agent run --silent trace:run
```

Save `correlation_id` and `started_at` from that run for the [AWS trace checker](#generate-and-verify-one-trace) in the reference. Allow time for ingestion. If the reported tracing mode is `unknown`, ask the Runtime owner to confirm the mode. In dual mode, also find the matching ID in OpenAI Traces. See the [trace verification instructions](docs/tracing-and-publication.md#trace-verification-is-a-separate-step) for both tracing modes.

[AgentCore Evaluations](docs/aws-evaluation.md) provides an optional AWS-native alternative. It invokes a dedicated non-production Runtime, waits for completed CloudWatch spans, and scores them with built-in evaluators. Those evaluators need prompt, response, and tool content, so the Runtime owner must approve and enable content capture there. Evaluation runs separately from ordinary ChatGPT requests.

## 6. Optionally invoke an existing AWS Runtime

Skip this step if you are following the default local path or already ran `smoke:live` for this Runtime. For an existing Runtime, this step makes two real `InvokeAgentRuntime` calls through the AWS SDK: a DAL-to-MDW search, followed by a status check for the first result. It validates both responses and checks that the flight and date stay the same. Trace and session identifiers are omitted from this step's output.

Check `AWS_PROFILE`, `AGENTCORE_RUNTIME_AGENT_ARN` and `AGENTCORE_RUNTIME_REGION` against the [existing Runtime configuration](docs/existing-agentcore-runtime.md#required-configuration). Run this command from `notebooks` with the built adapter. These AWS calls can incur charges.

```bash
uv run --project ../runtime-agent --python 3.12 --locked --extra dev --env-file ../.env python ../runtime-agent/flight_demo.py --live
```

## 7. Test the plugin connection in ChatGPT through Secure MCP Tunnel

If you chose an existing Runtime, complete step 6 first. After the checks pass, run `cd ..` from `notebooks` to return to the project root. Use this checklist alongside the [server instructions](#6-start-and-test-the-mcp-server) and [connection walkthrough](#7-connect-the-mcp-server-to-chatgpt). You only need to create the connection once.

1. Start the private MCP server with `npm start` from `mcp-adapter/`; it listens on `http://127.0.0.1:8787/mcp`.
2. Confirm that a Platform administrator created the hosted tunnel, associated it with the correct OpenAI organization and ChatGPT workspace, and gave you the complete tunnel ID and a runtime key with **Tunnels Read + Use**. Then configure an OpenAI `tunnel-client` profile with that tunnel ID and the loopback MCP URL.
3. Run `tunnel-client doctor --profile agentcore-cookbook --explain`, then `tunnel-client run --profile agentcore-cookbook`, and wait for `http://127.0.0.1:8080/readyz`.
4. Enable Developer mode under **Settings → Security and login** before opening [ChatGPT Plugins](https://chatgpt.com/plugins). If the setting or Plugins page is unavailable, ask the workspace administrator to check the workspace policy.
5. On the Plugins page, select the plus button, enter a user-facing name and description, then choose **Tunnel** under **Connection** and select or paste the complete tunnel ID.
6. Choose **No authentication**. The tunnel runtime key authenticates `tunnel-client` to the tunnel service; do not paste it into the plugin form. Create the plugin connection and wait for automatic tool discovery to list `search_flights`, `get_upcoming_status`, and `get_live_status`.
7. Add the plugin connection from the tools menu in a new conversation, then test search, upcoming-status, and live-status prompts.
8. Confirm booking requests cannot select a write tool.

The tunnel client opens the connection outbound. Keep the MCP server on loopback; do not publish port 8787 or add an inbound firewall rule. This step tests the connection in ChatGPT; it does not validate other OpenAI product surfaces.

A successful test gives you a working private plugin connection. Before a public release, your team still needs to arrange a public service endpoint and resolve operating and publishing ownership, licensing, privacy and security reviews, and any required submission approval. The repository's MIT License covers the code; it does not provide release approval. See [publication requirements](docs/tracing-and-publication.md#private-testing-is-not-public-distribution).

## Conclusion

You have followed a flight request through validated MCP inputs, an Agents SDK workflow, and a widget that displays the result in ChatGPT. The example shows how a private tool server can use a Bedrock model while keeping credentials out of the widget.

The local checks validate the sample logic and integration contracts without cloud credentials. The optional live steps let you evaluate fresh agent responses, verify trace delivery, and test the private ChatGPT connection in your environment.

To adapt the example:

1. Replace the sample functions in [tools.py](runtime-agent/tools.py) with read-only calls to an approved service, such as an inventory or order-status API.
2. Update the [Python schemas](runtime-agent/schemas.py), [MCP tool registrations](mcp-adapter/server.ts), [MCP response schemas](mcp-adapter/schemas/flight.ts), and [widget](mcp-adapter/widget/flight-widget.ts) together. Preserve strict validation, read-only annotations, and credential isolation.
3. Add representative successes, malformed inputs, and unsupported actions to the [evaluation fixtures](runtime-agent/evals/fixtures/flight-status-results.jsonl). Run local checks before evaluating the real agent.
4. Configure your approved Bedrock model, tunnel, and tracing destinations. Your team can keep the agent local or supply an existing Runtime for hosted execution.

Stop the MCP server and tunnel client when you finish testing; see the [operating instructions](#10-everyday-operation). The [architecture guide](docs/openai-agentkit-cookbook.md) and [AWS IAM guide](docs/aws-iam.md) cover the hosting and access decisions for your own service.

## Contributors

This cookbook is a joint collaboration between OpenAI and Eliza.

- [Rohan Awasthi](https://www.linkedin.com/in/rohan-awasthi-4a5208233/) (Eliza)
- [Chuck Hernandez](https://www.linkedin.com/in/chuck-hernandez/) (Eliza)
- [Syed Ahmed](https://www.linkedin.com/in/syed-a-usanaemeaapeastwest/) (OpenAI)
- [Steven McAteer](https://www.linkedin.com/in/steven-mcateer/) (Eliza)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/notebooks/chatgpt_agents_sdk_aws_agentcore_cookbook.ipynb).

## Setup and operations reference

The [AgentCore project root](https://github.com/openai/openai-cookbook/tree/main/examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook) contains `notebooks`, `runtime-agent` and `mcp-adapter`. If you are still in `notebooks`, run `cd ..` to return to the project root.

The tunnel client opens an outbound HTTPS connection. The MCP server remains on
loopback and does not require a public URL or inbound firewall rule. Real agent
runs call cloud services and can create usage charges.

Commands assume macOS or Linux with Bash or Zsh. Windows developers should use
WSL 2.

## Before you start

This workflow crosses AWS, OpenAI Platform, and ChatGPT workspace boundaries.
Before starting, confirm that you have:

- an AWS account ID, approved Region, login profile, model entitlement, and
  Amazon Bedrock API key;
- membership in the required OpenAI organization and, for optional dual-mode
  trace export, the project associated with `OPENAI_TRACE_API_KEY`;
- access to a ChatGPT workspace that permits Developer mode and plugin
  creation;
- the complete hosted Secure MCP Tunnel ID and a tunnel runtime API key for a
  principal with **Tunnels Read + Use**; and
- a Platform administrator who can create the hosted tunnel and associate it
  with the correct OpenAI organization and ChatGPT workspace.

The repository cannot create the hosted tunnel or its organization-to-workspace
association. The detailed developer and administrator permissions are listed
in the matrix in step 1.

## Components and network boundaries

- **Model Context Protocol (MCP)** lets ChatGPT discover tools, call them with
  structured inputs, and receive structured results. The MCP adapter is the
  server that exposes the three flight tools and validates their inputs and
  outputs against schemas, which define the accepted fields and values.
- **The widget** is a small HTML view inside ChatGPT. It renders the validated
  tool result without calling the flight backend itself.
- **The local agent** uses the OpenAI Agents SDK to run the read-only function
  tool selected for each action. Amazon Bedrock supplies the model through an
  OpenAI-compatible endpoint.
- **Tracing** records the steps, timing, and errors in a run. A span represents
  one operation, such as a tool call. AWS AgentCore Observability receives the
  traces by default; dual mode also exports them to OpenAI Traces.

An **AgentCore Runtime** is AWS's managed agent hosting service. Its **Amazon
Resource Name (ARN)** identifies the resource to invoke when you choose the
optional deployed path.

To adapt the cookbook, replace the sample tool implementations and data in
`runtime-agent/tools.py`, preserve the strict MCP request/response schemas,
then change the widget copy and rendering for your domain. Configure your own
Bedrock Region/model, tunnel placement, and tracing destination without putting
credentials in the widget or source tree. The deeper component and trust-boundary
explanation is in [Architecture and trust boundaries](docs/openai-agentkit-cookbook.md).

## Command conventions

Start each section of this reference in the project root unless the step says
otherwise. The commands use the `.env` file in that directory.
Commands that target a component use `npm --prefix <component>` or
`uv run --project <component>`.

When opening a new terminal, replace the sample path starting with `/path/to/`
with the full path to your project root. Keep the `/mcp-adapter` suffix where shown.

## 1. Choose the execution path and request access

Use the **local agent** path unless your enterprise gives you an existing
AgentCore Runtime ARN and an invoke-only role.

The Secure MCP Tunnel required in step 7 must be provisioned outside this
repository. A Platform administrator creates the hosted tunnel, associates it
with the exact OpenAI organization and ChatGPT workspace, and gives the
developer both the complete `tunnel_...` ID and a runtime key with **Tunnels
Read + Use**. The developer cannot complete that setup with `tunnel-client`
alone.

### Runtime ZIPs are not a setup step

The default path runs the checked-in agent locally and does not create or
consume a deployment ZIP. The optional deployed path invokes an existing
Runtime; its owner remains responsible for its CodeZip artifact, deployment,
and rollback. Do not copy local `dist/` artifacts into a Cookbook submission.

### Enterprise least-privilege matrix

| What the developer will use | Minimum developer access | What enterprise IT or an administrator must provide |
| --- | --- | --- |
| Local agent and Amazon Bedrock model | Approved AWS login/profile, model entitlement, and an Amazon Bedrock API key for `bedrock-mantle` | AWS account ID, Region, login method, enabled `openai.gpt-oss-120b`, and the API key or permission to create it |
| AWS telemetry from the local agent | `logs:DescribeLogStreams`, `logs:CreateLogStream`, and `logs:PutLogEvents` for `/aws/bedrock-agentcore/runtimes/chatgpt-agentcore-cookbook-local`; `xray:PutTraceSegments`, `xray:PutTelemetryRecords`, `xray:GetSamplingRules`, `xray:GetSamplingTargets`, and `xray:GetSamplingStatisticSummaries`; `cloudwatch:PutMetricData` restricted to the `bedrock-agentcore` namespace | Create the log group, enable CloudWatch Transaction Search, configure span ingestion and the X-Ray trace destination, and attach the scoped publishing policy from [AWS IAM details](docs/aws-iam.md#local-agent-telemetry-publisher) |
| Required observability preflight | `xray:GetTraceSegmentDestination`, `logs:DescribeResourcePolicies`, `logs:DescribeLogGroups`, and `servicequotas:ListServiceQuotas` with `Resource: "*"`; `logs:DescribeLogStreams` on the configured verification group (`aws/spans` by default) | Attach the [preflight reader policy](docs/aws-iam.md#observability-preflight-reader) to the identity running preflight, or provide a separate approved reader profile for that command |
| Existing AgentCore Runtime instead of the local agent | `bedrock-agentcore:InvokeAgentRuntime` on the exact parent Runtime ARN and selected endpoint ARN | Runtime ARN, endpoint ARN, qualifier, Region, assumable invoke-only role, and confirmation that the Runtime owner manages deployment, credentials, and observability |
| Optional dual-mode OpenAI trace export and OpenAI Traces console | OpenAI organization **Reader**, project **Member** for the project associated with `OPENAI_TRACE_API_KEY`, and that project's trace API key | Add the developer to the organization and project; provide the key or permission to create it. Organization Owner and project Owner are not required for project trace use |
| Secure MCP Tunnel runtime | Platform principal with **Tunnels Read + Use**, its runtime API key, and ChatGPT Developer mode/plugin creation access | A Platform administrator with **Tunnels Read + Manage** creates the hosted tunnel, associates it with the exact Platform organization and ChatGPT workspace, and returns the complete `tunnel_...` ID |
| Promptfoo actual-agent evaluations | Same local model and AWS telemetry-publishing access used by the local agent; OpenAI trace access only when `COOKBOOK_TRACING_MODE=dual` | No dataset or additional evaluation service is required; the checked-in JSONL is used directly |
| AWS AgentCore on-demand evaluations | A separate assumable evaluation role: exact Runtime and endpoint invocation; `bedrock-agentcore:GetEvaluator` for the three built-ins; `bedrock-agentcore:Evaluate` with `Resource: "*"`; `logs:StartQuery` on the evaluation Runtime log group and `aws/spans`; `logs:GetQueryResults` with `Resource: "*"`; `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream`, `bedrock:Converse`, and `bedrock:ConverseStream` on the approved judge model or inference profile | A dedicated non-production evaluation Runtime deployed with approved message-content capture, its exact ARNs/log group/qualifier, enabled Transaction Search, judge-model access, and the evaluation role. No CDK, S3, ECR, Runtime-management, `iam:PassRole`, Lambda, or custom-evaluator permissions are needed by the developer |
| AWS console viewing of sessions and traces | Optional read-only CloudWatch/Application Signals access, such as the enterprise-approved equivalent of `CloudWatchApplicationSignalsReadOnlyAccess` | Attach the read-only policy or assign an administrator to verify ingestion. This access is not required for telemetry to be written |

Two IAM details matter:

- AgentCore Runtime invocation must authorize both the parent Runtime and the
  selected endpoint.
- AWS supports log-group scoping for `logs:StartQuery`, but not for
  `logs:GetQueryResults`; the latter accepts a query ID and therefore requires
  `Resource: "*"`.

Full policy shapes are in [AWS IAM and permissions](docs/aws-iam.md). The
copyable request for the optional AWS evaluation role is in
[AWS evaluation access request](docs/aws-evaluation.md#what-to-request-from-your-aws-administrator).

The keys are not interchangeable:

- `OPENAI_API_KEY` is issued by Amazon Bedrock and calls the model.
- `OPENAI_TRACE_API_KEY` is issued by OpenAI Platform and exports traces only
  when explicit dual mode is selected.
- `CONTROL_PLANE_API_KEY` is the Secure MCP Tunnel runtime key.

## 2. Install the required software

Install:

- [Git](https://git-scm.com/install/)
- Python 3.12 for the walkthrough.
  The agent itself also supports Python 3.10.
- Node.js 26.x with npm for the MCP adapter and the Promptfoo evaluations
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/)
- AWS CLI v2
- `curl`

Verify:

```bash
git --version
node --version
npm --version
uv --version
aws --version
curl --version
```

## 3. Clone and install the project

If you already have a Cookbook checkout, start in the project root and skip this block. Otherwise, start in the directory where you want to clone the repository.

```bash
git clone https://github.com/openai/openai-cookbook.git
cd openai-cookbook/examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook
```

Prepare the configuration file in the project root. This keeps any existing settings.

```bash
test -f .env || install -m 600 .env.example .env
chmod 600 .env
```

If you finished the offline walkthrough, you already installed the dependencies and built the adapter. Continue to [configuration](#4-configure-the-selected-execution-path). Otherwise, run the following commands from the project root.

```bash
cd runtime-agent
uv sync --locked --extra dev
npm ci

cd ../mcp-adapter
npm ci
npm run build
cd ..
```

Do not relax the `.env` file mode or commit the file.

## 4. Configure the selected execution path

### Standard local-agent path

Set these values in the root `.env`:

```dotenv
COOKBOOK_EXECUTION_MODE=local
AWS_REGION=us-west-2

OPENAI_BASE_URL=https://bedrock-mantle.us-west-2.api.aws/v1
OPENAI_API_KEY=<Amazon Bedrock API key>
OPENAI_AGENTS_MODEL=openai.gpt-oss-120b
COOKBOOK_TRACING_MODE=aws
# Optional reproducible override; omit it to use UTC today plus 45 days.
COOKBOOK_DEMO_TRAVEL_DATE=
```

For the standard local path, use the approved Region in both `AWS_REGION` and `OPENAI_BASE_URL`. The
cookbook intentionally accepts only the canonical
`https://bedrock-mantle.<region>.api.aws/v1` format; review AWS documentation,
then update and test the validator before using any future endpoint format.
If your shell also sets `AWS_DEFAULT_REGION`, it must match `AWS_REGION`.
`AGENTCORE_RUNTIME_REGION` is intentionally blank in `.env.example`: set it
only for deployed mode, to the Region in the supplied Runtime ARN. It takes
precedence for that Runtime invocation.
Keep the normal privacy defaults:

```dotenv
OPENAI_TRACE_INCLUDE_SENSITIVE_DATA=0
OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false
DISABLE_ADOT_OBSERVABILITY=false
OTEL_SDK_DISABLED=false
```

The standard telemetry records session, trace, span, tool, timing, error, and
usage structure without storing raw user prompts, model responses, or tool
content. AWS-only mode neither requires nor configures an OpenAI trace key.

To export to both AWS and OpenAI Traces, make that decision explicitly and use
a separate OpenAI Platform project credential:

```dotenv
COOKBOOK_TRACING_MODE=dual
OPENAI_TRACE_API_KEY=<OpenAI Platform project API key>
# Optional project routing; never send this to the Bedrock model endpoint.
OPENAI_PROJECT_ID=
```

The runtime rejects a missing or reused model key in dual mode. Do not set the
legacy `OPENAI_TRACING_ENABLED` toggle to select a destination.

Save the root `.env` before starting the MCP server in step 6. If the server is
already running, stop it with `Ctrl+C` and run `npm start` again; the tracing
mode is read when the server process starts.

### Optional existing-Runtime path

Use this path only with values supplied by the Runtime owner:

```dotenv
COOKBOOK_EXECUTION_MODE=deployed
AGENTCORE_RUNTIME_REGION=us-west-2
AGENTCORE_RUNTIME_AGENT_ARN=arn:aws:bedrock-agentcore:<REGION>:<ACCOUNT_ID>:runtime/<RUNTIME_ID>
AGENTCORE_RUNTIME_QUALIFIER=DEFAULT
```

The developer's profile must assume the invoke-only role from the permission
matrix. The Runtime—not the developer workstation—owns model credentials and
AWS telemetry publishing in this path. See
[existing Runtime setup](docs/existing-agentcore-runtime.md) for endpoint
details.

### Verify configuration without printing secrets

```bash
awk -F= '
  $1 == "OPENAI_API_KEY" || $1 == "OPENAI_TRACE_API_KEY" || $1 == "COOKBOOK_TRACING_MODE" {
    print $1 ": " (length($2) > 0 ? "set" : "MISSING")
  }
' .env

git check-ignore .env
```

The Bedrock model-key check is required for the local path. The OpenAI trace
key is required only when `COOKBOOK_TRACING_MODE=dual`. `git check-ignore` must
print `.env`.

## 5. Sign in to AWS and run the preflight

Replace `agentcore-dev` with the profile supplied by IT.

For IAM Identity Center:

```bash
aws sso login --profile agentcore-dev
aws sts get-caller-identity --profile agentcore-dev
export AWS_PROFILE=agentcore-dev
```

For environments using `aws login`:

```bash
aws login --profile agentcore-dev --region us-west-2
aws sts get-caller-identity --profile agentcore-dev
export AWS_PROFILE=agentcore-dev
```

Stop if the account or principal is not the one returned by the access request.
If the enterprise uses the default AWS credential chain, omit `AWS_PROFILE`.

Run the read-only observability preflight before a credentialed invocation:

The identity running this command needs the
[preflight reader policy](docs/aws-iam.md#observability-preflight-reader).
The telemetry publisher, Runtime invoke-only role, and Logs Insights query
permissions alone are insufficient.

```bash
uv run --project runtime-agent --locked --env-file .env -- \
  ./scripts/aws-observability-preflight.sh
```

If your administrator provides a separate reader profile, prefix this command
with `AWS_PROFILE=agentcore-observability-reader`, using the supplied profile
name. Apply that override only to preflight, retaining your publisher or
invoke profile for subsequent smoke calls. Both profiles must use the approved
account, Region, and verification group.

This loads the cookbook Region and observability settings from the root `.env`
while preserving `AWS_PROFILE` from the shell. It checks the selected account
and Region, Transaction Search destination,
log-group/stream and resource-policy visibility, and the CloudWatch Logs quota
catalog. It does not create, modify, deploy, or invoke anything. See
[tracing and publication boundaries](docs/tracing-and-publication.md) for how
to interpret a failed check.

If you came from the offline walkthrough, run `cd notebooks` now and return to [the live steps](#evaluate-fresh-responses-from-the-local-agent).

Otherwise, choose one smoke test for the selected path. Both tests make live calls and can incur charges. Skip `smoke:live` if you already ran `flight_demo.py --live` against the same Runtime.

For the local path:

```bash
npm --prefix mcp-adapter run smoke:agent
```

For the existing-Runtime path:

```bash
npm --prefix mcp-adapter run smoke:live
```

Each smoke test searches DAL to MDW for the configured future demo date,
then checks the first result's live status. Resolve
that date at any time with `npm --prefix runtime-agent run --silent demo-date`.
Expected output contains `executionMode: "local"` or `executionMode: "deployed"`
accordingly.

A valid response proves agent execution, not trace delivery. Trace verification
comes after the plugin tool call in step 8.

## 6. Start and test the MCP server

In terminal 1:

```bash
cd /path/to/chatgpt-agents-sdk-aws-agentcore-cookbook
export AWS_PROFILE=agentcore-dev
cd mcp-adapter
npm start
```

Expected startup message:

```text
Flight MCP server listening on http://127.0.0.1:8787/mcp
```

In terminal 2, check health:

```bash
curl -fsS http://127.0.0.1:8787/
```

Expected response:

```json
{"status":"ok","mcp":"/mcp"}
```

List tools:

```bash
cd /path/to/chatgpt-agents-sdk-aws-agentcore-cookbook/mcp-adapter
npx -y @modelcontextprotocol/inspector@1.0.0 \
  --cli http://127.0.0.1:8787/mcp \
  --transport http \
  --method tools/list
```

The list must include:

- `search_flights`
- `get_upcoming_status`
- `get_live_status`

In terminal 2, stay in `mcp-adapter` and make one real tool call. This can incur charges.

```bash
DEMO_TRAVEL_DATE="$(npm --prefix ../runtime-agent run --silent demo-date)"
npx -y @modelcontextprotocol/inspector@1.0.0 \
  --cli http://127.0.0.1:8787/mcp \
  --transport http \
  --method tools/call \
  --tool-name get_live_status \
  --tool-arg flight_number=ELZ1234 \
  --tool-arg origin=DAL \
  --tool-arg destination=MDW \
  --tool-arg travel_date="$DEMO_TRAVEL_DATE"
```

The tools use deterministic sample data and never book, change, or cancel a
flight.

## 7. Connect the MCP server to ChatGPT

Do not continue until the direct MCP tool call succeeds.

Before starting the tunnel setup, coordinate with an OpenAI Platform
administrator. The administrator must:

- create the hosted Secure MCP Tunnel;
- associate it with the correct OpenAI organization and ChatGPT workspace; and
- give the developer the complete `tunnel_...` ID and a tunnel runtime key for
  a principal with **Tunnels Read + Use**.

These actions happen outside this repository. Running `tunnel-client init`
creates a local profile that uses an existing hosted tunnel; it does not create
the tunnel or associate it with an organization or workspace.

Developer mode must also be enabled before opening the ChatGPT Plugins page.
Until it is enabled, the Plugins page or controls for adding a connection may
not be visible. If the Developer mode setting is unavailable, ask the ChatGPT
workspace administrator to check the workspace policy.

### Install the tunnel client

Download the organization-approved release from
[OpenAI tunnel-client releases](https://github.com/openai/tunnel-client/releases/latest)
or the organization's Platform tunnel settings. Example:

```bash
mkdir -p "$HOME/.local/bin"
install -m 0755 /path/to/extracted/tunnel-client "$HOME/.local/bin/tunnel-client"
export PATH="$HOME/.local/bin:$PATH"
tunnel-client --version
```

> **macOS security note:** If macOS blocks `tunnel-client` because it cannot
> verify the developer, open **System Settings → Privacy & Security**, select
> **Allow Anyway** for `tunnel-client`, then run the command again. Use only the
> organization-approved release.

### Create the local tunnel profile once

```bash
export CONTROL_PLANE_API_KEY="<OpenAI tunnel runtime API key>"

tunnel-client init \
  --sample sample_mcp_remote_no_auth \
  --profile agentcore-cookbook \
  --tunnel-id "tunnel_0123456789abcdef0123456789abcdef" \
  --mcp-server-url "http://127.0.0.1:8787/mcp"
```

Use the complete tunnel ID exactly once. Skip `init` if the profile already
exists.

### Run and verify the tunnel

Keep the MCP server running. In terminal 2:

```bash
export CONTROL_PLANE_API_KEY="<OpenAI tunnel runtime API key>"
tunnel-client doctor --profile agentcore-cookbook --explain
tunnel-client run --profile agentcore-cookbook
```

In terminal 3:

```bash
curl -fsS http://127.0.0.1:8080/readyz
```

Do not continue until the tunnel reports ready.

### Create the ChatGPT plugin connection

1. In ChatGPT, open **Settings → Security and login** and turn on **Developer
   mode** before opening the Plugins page. Availability can depend on account
   and workspace policy.
2. Open [ChatGPT Plugins](https://chatgpt.com/plugins) and select the plus
   button. If the page or plus button is not visible, confirm that Developer
   mode is enabled and permitted by the workspace.
3. Enter a user-facing name and description for the plugin connection.
4. Under **Connection**, choose **Tunnel**, then select the hosted tunnel or
   paste its complete `tunnel_...` ID.
5. For the authentication type, choose **No authentication**. The tunnel
   runtime key authenticates `tunnel-client` to the tunnel service; do not paste
   `CONTROL_PLANE_API_KEY` into the plugin form.
6. Create the connection. ChatGPT starts tool discovery automatically; wait for
   it to list `search_flights`, `get_upcoming_status`, and `get_live_status`,
   then review the discovered metadata.
7. Start a new conversation, add the plugin connection from the tools menu,
   choose any future date in
   `YYYY-MM-DD` format, and ask:

   > Find flights from DAL to MDW on `<YYYY-MM-DD>`, then check the live status
   > of the first result.

If the tunnel is unavailable or workspace association fails, return to the
Secure MCP Tunnel row in the permission matrix. Local code cannot create the
hosted tunnel or repair an organization-to-workspace association.

You now have a private plugin connection for testing in ChatGPT Developer mode.
Before making it publicly available, your team needs a public service endpoint,
an operating and publishing owner, product and security/privacy reviews, and
any required listing approval. The [MIT License](https://github.com/openai/openai-cookbook/blob/main/LICENSE) covers this
repository's code; it does not provide release approval. See the
[publication requirements](docs/tracing-and-publication.md#private-testing-is-not-public-distribution).

## 8. Verify sessions and traces

Normal ChatGPT plugin usage creates operational telemetry for the activity that
passes through this plugin:

- one stable, hashed `chatgpt-...` session identifier when ChatGPT supplies
  `openai/session`;
- separate traces for individual requests and MCP tool calls in that session;
- spans for agent, model, and tool operations.

If ChatGPT does not supply `openai/session`, the adapter uses a new identifier
for each invocation and those calls cannot be grouped into one session.

| Execution path | OpenAI | AWS |
| --- | --- | --- |
| Local agent, `COOKBOOK_TRACING_MODE=aws` | Not configured | Local ADOT publishes service `chatgpt-agentcore-cookbook-local` using the developer's scoped telemetry role |
| Local agent, `COOKBOOK_TRACING_MODE=dual` | Workflow `ChatGPT flight agent (local)` | Local ADOT publishes service `chatgpt-agentcore-cookbook-local` using the developer's scoped telemetry role |
| Existing Runtime | Configured only when the Runtime owner explicitly selects dual mode | The Runtime execution role and AgentCore service publish the Runtime session and traces |

For dual mode, open [OpenAI Traces](https://platform.openai.com/traces) and
select the organization and project associated with `OPENAI_TRACE_API_KEY`. A
least-privilege developer is an organization Reader and project Member. Because
OpenAI's published role matrix does not list the Traces page separately,
enterprises should verify this once using a real non-admin project Member.

AWS telemetry is stored in CloudWatch and surfaced through AgentCore
Observability. In the AWS console, select the same account and Region used by
the MCP-server terminal, then open **CloudWatch → GenAI Observability → Amazon
Bedrock AgentCore** and use **Sessions View** or **Traces View**. For the local
path, select or filter for service `chatgpt-agentcore-cookbook-local`.
Developers do not need AWS read access for telemetry to be written. If the
developer cannot view it, either use the optional read-only permission in the
matrix or give the verifier:

- approximate invocation time;
- AWS Region;
- service or Runtime identifier;
- hashed session ID or trace correlation value, when available.

Do not send API keys. CloudWatch ingestion can take several minutes. A
successful agent response does not prove that either exporter accepted the
trace. Use the one trace-smoke sequence below; it generates the real correlation
values that the bounded AWS checker needs. Record any dual-mode OpenAI
confirmation separately as described in [tracing and publication boundaries](docs/tracing-and-publication.md#trace-verification-is-a-separate-step).

### Generate and verify one trace

If you already [sent a trace request](#send-one-request-to-check-tracing), use its output below. Otherwise, with the adapter built and the selected `.env` configured, run one live-status request from the project root. This uses the same route as the MCP server and can incur AWS and model charges.

```bash
npm --prefix runtime-agent run --silent trace:run
```

In `local` mode this uses the ADOT-instrumented Python worker, including its
correlation baggage and AWS-only credential filtering. In `deployed` mode it
invokes the configured AgentCore Runtime; it does not run the agent locally or
require local model credentials.

The JSON contains the actual returned session and invocation IDs. Copy
`correlation_id` and `started_at` from that exact output. For `local` mode, also
copy the printed `tracing_mode` (`aws` or `dual`). For `deployed` mode the smoke
prints `tracing_mode: "unknown"`: local `.env` settings do not configure or
verify the Runtime's exporters. Ask the Runtime owner to confirm `aws` or
`dual` before setting `TRACE_MODE`; do not pass `unknown` to the verifier.
Use the Runtime's Region and span log group for the deployed check.

Run the bounded, read-only AWS verification from the project root, which contains `runtime-agent/` and `.env`.

```bash
TRACE_ID='<correlation_id from trace:run output>'
TRACE_STARTED_AT='<started_at from trace:run output>'
TRACE_MODE='<aws or dual from local output, or confirmed by the Runtime owner>'

uv run --project runtime-agent --locked --env-file .env \
  python runtime-agent/verify_traces.py \
  --correlation-id "$TRACE_ID" \
  --started-at "$TRACE_STARTED_AT" \
  --tracing-mode "$TRACE_MODE"
```

The smoke leaves delivery `not_checked`; a successful response is not proof of
ingestion. `verified` means the exact correlation ID was found in the configured
AWS span log group. In AWS-only mode, the OpenAI destination correctly reports
`not_configured`. For confirmed dual mode, have a named project member confirm
the same ID in OpenAI Traces; the cookbook
does not use an undocumented trace-query API.

## 9. Run evaluations

All evaluation paths use
`runtime-agent/evals/fixtures/flight-status-results.jsonl`. They do not create a
dataset in Promptfoo, OpenAI, or AWS.

Choose the check you need. The table shows commands for `runtime-agent/`. Only `eval:agent` in this table makes live calls.

| Command | What it proves | Cloud calls |
| --- | --- | --- |
| `npm run eval:validate` and `npm run eval:run` | The checked-in response-contract cases remain internally valid | None |
| `npm run eval:agent:validate` | The actual-agent Promptfoo configuration is valid | None |
| `RUN_PROMPTFOO_AGENT_EVALUATION=1 npm run eval:agent` | Fresh local Agents SDK outputs satisfy the Runtime contract and exact expected behavior | Bedrock model plus configured trace exporters |
| `npm run eval:aws:validate` | AWS-tagged cases and ground truth are valid | None |

The overview table ends at `npm run eval:aws:validate` because validation is the
expected stopping point when the optional evaluation infrastructure has not
been provided. The live AWS evaluation command appears in step 6 of the
optional setup below and must run only after the required Runtime, role,
profile, and content-capture checks are complete.

### Recommended Promptfoo actual-agent evaluation

Promptfoo is the primary evaluator in this cookbook. The cookbook does not
create OpenAI Evals. OpenAI Traces is an optional observability view for the
agent runs, not a scoring service.

If you already ran [the Python evaluation](#evaluate-fresh-responses-from-the-local-agent), inspect its report. Each new `eval:agent` run generates fresh responses and can incur additional charges.

If you are in `notebooks`, run `cd ..` to reach the project root. For a new evaluation with npm, make sure you have [local agent credentials](#standard-local-agent-path) and an [active AWS session](#5-sign-in-to-aws-and-run-the-preflight). Validate the configuration if you skipped the offline walkthrough.

```bash
npm --prefix runtime-agent run eval:agent:validate
```

Choose **one** of the following commands from the project root. Replace `agentcore-dev` with your profile and leave the evaluation guard disabled in `.env`.

To run only the upcoming-status case, use this command.

```bash
AWS_PROFILE=agentcore-dev \
PROMPTFOO_AGENT_EVALUATION_CASE_IDS=upcoming-status \
RUN_PROMPTFOO_AGENT_EVALUATION=1 npm --prefix runtime-agent run eval:agent
```

To run all three cases, clear the case filter for this invocation.

```bash
AWS_PROFILE=agentcore-dev \
PROMPTFOO_AGENT_EVALUATION_CASE_IDS= \
RUN_PROMPTFOO_AGENT_EVALUATION=1 npm --prefix runtime-agent run eval:agent
```

Promptfoo receives the complete request, actual response,
expected response, assertions, and expected tool behavior directly. Normal
OpenAI and AWS trace exports retain the privacy defaults from step 4.

Results are saved privately under the ignored
`runtime-agent/evals/results/` directory.

### Optional AWS AgentCore on-demand evaluation

An invoke-only role cannot run the live evaluation. Complete these steps in
order:

1. From the project root, enter `runtime-agent/` and validate the AWS-tagged cases without making cloud calls. Stay in that directory for the rest of this evaluation.

   ```bash
   cd runtime-agent
   npm run eval:aws:validate
   ```

2. Ask the Runtime or AWS owner for a dedicated non-production evaluation
   Runtime, its Runtime ARN, qualifier, log group, and the separate evaluation
   role described in the permission matrix. If these have not been provided,
   stop after validation.

3. Configure the `agentcore-evaluation` profile in your local AWS config. Then
   set the Runtime-owner values in the root `.env` (`../.env` from
   `runtime-agent/`) while leaving both execution guards disabled:

   ```dotenv
   AGENTCORE_RUNTIME_REGION=us-west-2
   AGENTCORE_RUNTIME_AGENT_ARN=arn:aws:bedrock-agentcore:<REGION>:<ACCOUNT_ID>:runtime/<RUNTIME_ID>
   AGENTCORE_RUNTIME_QUALIFIER=DEFAULT
   AGENTCORE_EVALUATION_LOG_GROUP=/aws/bedrock-agentcore/runtimes/<RUNTIME_ID>-DEFAULT
   RUN_AWS_EVALUATION=0
   AGENTCORE_EVALUATION_CONTENT_CAPTURE_CONFIRMED=0
   ```

4. Verify that the profile resolves to the intended evaluation role:

   ```bash
   export AWS_PROFILE=agentcore-evaluation
   aws sts get-caller-identity
   ```

5. Have the Runtime owner confirm that the non-production Runtime has approved
   message-content capture enabled:

   ```text
   OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true
   ```

   The runner refuses to start until the Runtime owner confirms that content
   capture, retention, and access controls are approved.

6. Keep `AWS_PROFILE=agentcore-evaluation` set in the same shell and run the
   live AWS evaluation:

   ```bash
   AGENTCORE_EVALUATION_CONTENT_CAPTURE_CONFIRMED=1 \
   RUN_AWS_EVALUATION=1 \
   npm run eval:aws
   ```

The command invokes the evaluation Runtime, waits for its session spans, and
scores them with:

- `Builtin.Correctness`
- `Builtin.GoalSuccessRate`
- `Builtin.TrajectoryExactOrderMatch`

The synchronous on-demand API returns scores and the runner saves a redacted
local JSON report. It does not create a persistent AWS evaluation-run resource
or console URL. The associated sessions and traces appear in CloudWatch.

See [AWS evaluation details](docs/aws-evaluation.md) for wait controls,
troubleshooting, and evidence handling.

## 10. Everyday operation

Use the AWS profile selected in step 5. The example keeps the sample
`agentcore-dev` name.

Terminal 1:

```bash
cd /path/to/chatgpt-agents-sdk-aws-agentcore-cookbook
export AWS_PROFILE=agentcore-dev
cd mcp-adapter
npm start
```

Terminal 2:

```bash
export CONTROL_PLANE_API_KEY="<OpenAI tunnel runtime API key>"
tunnel-client run --profile agentcore-cookbook
```

Stop either process with `Ctrl+C`. Restart the MCP server after changing
`.env`; restart the tunnel client after changing its runtime key.

## 11. Troubleshooting

### Missing or rejected model key

If `OPENAI_API_KEY` is missing or Bedrock returns `401`, `403`, or an
expired-token error:

1. Renew the Amazon Bedrock API key.
2. Confirm that the key, model, and `OPENAI_BASE_URL` use the approved Region.
3. Restart the MCP server.

Do not send the key to the access team.

### OpenAI trace export returns `401`

Confirm that `OPENAI_TRACE_API_KEY` belongs to the selected OpenAI Platform
project and is not the Bedrock or tunnel key.

### Local AWS telemetry reports `AccessDenied`

Send the denied AWS action, Region, service name
`chatgpt-agentcore-cookbook-local`, and approximate time to the AWS access
team. Reference the local telemetry row in the permission matrix and
[AWS IAM details](docs/aws-iam.md).

### Existing Runtime invocation is denied

Confirm the account, Region, Runtime qualifier, and assumed role. IT must allow
`bedrock-agentcore:InvokeAgentRuntime` on both the exact parent Runtime and
endpoint ARNs.

### AWS evaluation is denied

An invoke-only role is expected to fail. Confirm that `AWS_PROFILE` selects the
evaluation role from the permission matrix. The denied action identifies
whether evaluator metadata, span query, evaluation, or judge-model access is
missing.

### Tunnel authentication or discovery fails

For `401 Unauthorized`, confirm that `CONTROL_PLANE_API_KEY` belongs to the
tunnel-owning organization and its principal has Tunnels Read + Use.

If the tunnel is missing from ChatGPT, ask the Platform/workspace administrator
to verify the workspace association and Developer mode. The error:

```text
We couldn't automatically verify the association between these workspaces and organizations.
```

means OpenAI could not verify the organization-to-workspace mapping. It is not
a local MCP or tunnel-client error. Ask the account team for a reviewed manual
association override if the administrator cannot complete the association.

For tool discovery, check:

```bash
curl -fsS http://127.0.0.1:8787/
tunnel-client doctor --profile agentcore-cookbook --explain
curl -fsS http://127.0.0.1:8080/readyz
```

### AWS login expired

```bash
aws sso login --profile agentcore-dev
aws sts get-caller-identity --profile agentcore-dev
```

Restart the MCP server after refreshing the login.

### A `.env` change is ignored

Exported shell variables override `.env`. Check variable presence without
printing values:

```bash
for name in OPENAI_API_KEY OPENAI_TRACE_API_KEY OPENAI_BASE_URL COOKBOOK_EXECUTION_MODE; do
  if printenv "$name" >/dev/null 2>&1; then
    printf '%s: exported\n' "$name"
  else
    printf '%s: not exported\n' "$name"
  fi
done
```

Unset stale values or open a clean terminal, then restart the server.

### Port `8787` or `8080` is already in use

On macOS:

```bash
lsof -nP -iTCP:8787 -iTCP:8080 -sTCP:LISTEN
```

On Linux:

```bash
ss -ltnp | grep -E ':(8787|8080)\b'
```

Stop only a process you recognize.

## Developer checks

Use the [flight walkthrough](#run-the-example-locally) for a quick local check. To run the full test suite after a change, start in the project root with the dependencies from step 3 installed. The suite repeats the adapter and evaluation checks from the walkthrough. Node.js 26 runs the TypeScript evaluation scripts directly.

The offline Promptfoo run should pass all 15 fixtures, including the cases that expect the contract to reject an invalid response.

```bash
cd runtime-agent
npm run typecheck
npm test
npm run eval:validate
npm run eval:run
npm run eval:agent:validate
npm run eval:aws:validate
uv run --locked --extra dev pytest
uv run --locked --extra dev ruff check .
uv run --locked --extra dev ruff format --check .
uv run --locked --extra dev ty check
uv audit --locked

cd ../mcp-adapter
npm run build
npm run typecheck
npm run test
```

To test the built widget offline, run `npm run test:browser` from `mcp-adapter/`
with Google Chrome installed. For another Chromium installation, set
`CHROME_PATH` to its executable. The test simulates the host and checks that
the widget renders flight data without making network requests.

## Verify the deployment

You have connected a private tool server to ChatGPT, followed a flight request
through the Agents SDK workflow, and displayed validated results in a widget.
The checks cover different parts of that integration: local tests validate
contracts, fresh evaluations check agent responses, and matching traces confirm
telemetry delivery. Complete the live steps to verify your configured model,
Runtime, or ChatGPT connection.

To adapt the example, replace the sample functions in
[runtime-agent/tools.py](runtime-agent/tools.py) with read-only calls to your
service. Update the Python and MCP schemas, widget, and evaluation cases
together, then rerun the checks. Keep credentials outside the widget and source
tree, and choose hosting and tracing settings with your platform team. Stop
the MCP server and tunnel client with `Ctrl+C` when you finish testing.

## References

- [Architecture and trust boundaries](docs/openai-agentkit-cookbook.md)
- [Existing AgentCore Runtime](docs/existing-agentcore-runtime.md)
- [AWS AgentCore Evaluations](docs/aws-evaluation.md)
- [AWS IAM policy shapes](docs/aws-iam.md)
- [Flight walkthrough](#run-the-example-locally)
- [OpenAI Secure MCP Tunnels](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- [OpenAI Platform project roles](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform)
