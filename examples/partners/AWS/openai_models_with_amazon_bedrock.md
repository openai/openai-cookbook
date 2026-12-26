# Getting Started with OpenAI Models on Amazon Bedrock

OpenAI models on Amazon Bedrock expose an OpenAI-compatible Responses API surface for production workflows that need text generation, structured outputs, application tools, direct file inputs, response state, prompt caching, and background work. This cookbook keeps the examples concrete by building a support-assistant workflow for **BrightCart**, a fictional retailer handling delayed and damaged-order replacement requests.

You will use the OpenAI Python SDK for normal application calls and a small raw HTTPS helper when it is useful to inspect the exact request body. The flow starts with setup and a minimal preflight, then layers on response lifecycle, model controls, structured JSON, application tools, file input, state management, caching, background processing, context compaction, operations checks, and cleanup.

You will learn how to:

1. Configure a Bedrock-hosted OpenAI model with Bedrock-specific environment variables.
2. Verify the Responses endpoint and inspect response schema, usage metadata, and normalized errors.
3. Send text requests with both raw HTTPS and the OpenAI SDK.
4. Generate schema-constrained JSON and lighter JSON-mode handoffs.
5. Call application-managed function tools, parallel tools, and custom text tools.
6. Send a direct PDF input, continue stateful and stateless conversations, and carry encrypted reasoning context.
7. Use prompt caching, background mode, compaction, operational smoke checks, and stored-response cleanup.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/bedrock_responses.py).

```bash
cd examples/partners/AWS
uv run --python 3.12 --with-requirements bedrock-requirements.txt bedrock_responses.py
```

The offline run dispatches a local function call for order `ORDER-8831`. Look for status `delayed` and a nonzero PDF size. No bearer token is needed.

## 1. Configure Amazon Bedrock

The live tour makes multiple billable calls, creates stored responses and starts a background task. It attempts to delete tracked responses on exit. Review the cleanup table for failures. Use a development account and synthetic inputs.

Set `AWS_BEARER_TOKEN_BEDROCK` through your secret manager. The script builds the regional Bedrock Mantle endpoint from `AWS_REGION`. Pick a model available to your account in that region. For example, run the following from the same directory.

```bash
AWS_REGION=us-west-2 BEDROCK_MODEL=openai.gpt-5.4 uv run --python 3.12 --with-requirements bedrock-requirements.txt bedrock_responses.py --live
```

The script prints each request shape and its result. It stops on a failed preflight. After cleanup, any warning in the summary makes the script exit with a nonzero status. A reported cache miss is a valid result. Set `BEDROCK_RESPONSIVENESS_CHECK=0` to skip the additional latency measurements.

### 1.1 Discover available models

Discover available models when the selected endpoint exposes model-list metadata, then choose the model for the rest of the example. If `BEDROCK_MODEL` is set, the example uses that value; otherwise it prefers `openai.gpt-5.4`. The model-list call is optional because some compatible endpoints may allow inference even when model metadata is unavailable. Inspect the selected model and any returned catalog rows.

### 1.2 Review the helper functions

Define shared helpers for the workflow. These helpers render request shapes, normalize API errors, send raw HTTPS requests, wrap SDK calls with optional retries, extract `output_text`, summarize token usage, track stored response IDs, and display compact tables. The examples below stay focused on each API concept while the helpers handle repeated mechanics. Inspect this section if you want to understand how response text, usage, errors, and cleanup are processed.

### 1.3 Verify the endpoint

The first live call is intentionally tiny. It sends a minimal Responses request with `store=false` and a short text instruction so you can catch setup issues before running richer examples. Inspect the request shape, returned text, status, model, output item types, and token usage.

### 1.4 Normalize API errors

Production integrations need consistent error logging for status codes, retry decisions, request IDs, and response bodies. This section documents the normalized error shape used by the example without intentionally making a failing request. Later steps use the same shape when a live call fails or returns a non-2xx status.

## 2. Make Your First Responses Requests

This section shows the Responses request surface from two angles. First, you inspect and run a raw HTTPS request so the endpoint, headers, and JSON body are visible. Then you use the OpenAI SDK for the same kind of application workflow, which is the path most production code should prefer once configuration is correct.

### 2.1 Inspect the Raw HTTPS Request Shape

Build a minimal Responses payload for a BrightCart support-assistant reply and render a copy-pasteable `curl` command. The command references `$AWS_BEARER_TOKEN_BEDROCK` instead of embedding a token, and the example does not execute shell commands that put bearer tokens in process arguments. Inspect the `model`, `input`, `max_output_tokens`, and `store` fields.

### 2.2 Send the Raw HTTPS Request

Send the same request through the raw HTTPS helper. This section demonstrates the wire-level `POST /responses` path and extracts text from the response body by walking output items. Inspect the returned response ID, model, status, and text output to understand the schema your application receives.

### 2.3 Use the OpenAI SDK

The OpenAI SDK can call OpenAI-compatible APIs when you pass the Bedrock bearer token and base URL explicitly. This section sends a text-generation request through `client.responses.create`, sets `reasoning.effort` to `low`, and prints a compact response summary. Inspect the output text, token counts, output item types, and any reasoning-token metadata returned by the endpoint.

Official docs: [Reasoning models](https://developers.openai.com/api/docs/guides/reasoning) describes using reasoning effort with the Responses API.

### 2.4 Create and Retrieve a Response

The Responses API can store a response and retrieve it later by ID. This pattern is useful for audit trails, debugging, and follow-up turns that reference prior context. This section creates a stored response, tracks the ID for cleanup, retrieves it, and compares the retrieved text and usage metadata.

### 2.5 Add Reasoning Effort, Service Tier, and Prompt Cache Parameters

Model controls travel alongside the normal input. This request combines `reasoning.effort`, `service_tier`, `prompt_cache_key`, and `prompt_cache_retention` so you can see how operational controls and prompt-cache metadata appear in the same response schema as ordinary text output. Inspect `service_tier`, `cached_input_tokens`, reasoning token metadata, and total token usage.

This short request shows where to find cache usage. Section 7 compares two requests to check for reuse.

The script selects `prompt_cache_retention` from the model ID. It uses `in_memory` for `openai.gpt-5.4` and `24h` for `openai.gpt-5.5`, which requires extended prompt caching.

## 3. Generate Structured JSON

Structured JSON turns model output into data that application code can parse, validate, and route. This section compares strict schema-constrained output with lighter JSON mode. Use Structured Outputs when your application needs a contract; use JSON mode when valid JSON is enough but the exact schema can remain flexible.

### 3.1 Define the Structured Output Schema

Define the support-ticket schema used by the next live request. The schema lists the exact fields the application expects, including category, priority, sentiment, summary, required actions, and escalation status. Inspect the request shape to see how `text.format.type="json_schema"`, `strict=true`, and the JSON Schema are attached to a normal Responses request.

### 3.2 Validate Schema-Constrained Output

Call the model with the schema from the previous step, parse the returned text as JSON, and validate important fields in Python. The API request asks for schema adherence, while application-side validation still checks that the returned object is suitable for downstream routing. Inspect the parsed object and the response summary.

### 3.3 Use JSON Mode

JSON mode asks the model to return a valid JSON object without enforcing a strict schema. This is useful for lightweight handoffs where you still want parsable output but can tolerate a looser contract. This section requests a support handoff object, parses it, and checks for the expected keys.

### 3.4 Control Verbosity from Reasoning Effort

Verbosity controls help tune the shape of generated prose, while reasoning effort controls how much reasoning work the model spends before answering. The example demonstrates `reasoning.effort` in the SDK and model-control step above; this section focuses on `text.verbosity` by sending compact and detailed versions of the same policy topic. Inspect the side-by-side text and token summaries to compare style and usage.

## 4. Add Application-Managed Tools

Function calling lets the model ask your application for data or actions, but your code remains responsible for executing tools and returning results. This section defines local BrightCart tools, then walks through a single function call, multiple independent calls, and a custom text tool. The examples keep tool outputs deterministic so the request loop is easy to inspect.

### 4.1 Define Local Tool Schemas and Functions

Define local sample tools for order status and customer profile lookups. The tool schemas describe the names, descriptions, argument shapes, required fields, and strictness that the model can use when deciding what to call. The Python functions stand in for application systems such as order management, CRM, or policy services.

### 4.2 Call a Function Tool

This section runs the basic function-calling loop. The first request gives the model an order-status tool and asks it to choose arguments. The application parses the returned `function_call`, runs the local Python function, sends a `function_call_output` item back, and asks for the final grounded answer. Inspect the tool arguments, local tool output, final model text, and response metadata.

### 4.3 Handle Multiple Tool Calls

Parallel tool calls let the model request more than one independent lookup from a single turn. This section allows two order-status lookups, executes each local function call, and sends both outputs back before asking the model to compare the active shipping issues. Inspect the returned order IDs and final answer to confirm that application data, not model memory, grounds the response.

### 4.4 Use a Custom Text Tool

Custom tools pass freeform text to application-owned logic instead of requiring a structured JSON argument object. This section defines a support-note normalizer, requests a custom tool call, and includes a local fallback if the endpoint returns ordinary text instead of a custom call. Inspect the output item types and the normalized note.

## 5. Send Direct File Input

Direct file input is separate from application-managed tools. A file can be included in the current Responses request as an `input_file` item alongside text instructions, which is useful when the model should read the file for this turn without setting up a retrieval index.

### 5.1 Attach a PDF as `input_file`

This section generates a tiny PDF transcript in memory, attaches it as base64 file data, and asks for exact JSON fields from the document. Check the ticket ID, customer, order ID, and product against the preview. The issue, requested resolution, and policy options must also be present and nonempty.

## 6. Manage Conversation State

Conversation state determines how follow-up turns receive prior context. The Responses API supports stored continuation with `previous_response_id`, and applications can also manage state themselves by resending relevant input history. This section compares both patterns, then shows encrypted reasoning context where supported.

### 6.1 Continue with `previous_response_id`

Use `previous_response_id` to continue from a stored response without resending the full prior prompt. The first request stores the BrightCart case details; the second request passes only the new follow-up instruction plus the previous response ID. Inspect whether the follow-up preserves the order, customer, issue, and next action.

### 6.2 Rebuild Stateless Context

Stateless continuation means the application sends the relevant history on every request. This is a good fit when your product already owns conversation storage, retention policy, or audit requirements. This section sends a short chat history plus a new handoff instruction and inspects the summary and token usage.

### 6.3 Carry Encrypted Reasoning Context

Reasoning-capable models may return reasoning items and encrypted reasoning content when requested. This section asks for encrypted reasoning metadata, carries prior response items into a follow-up request, and inspects whether encrypted content was returned. The hidden reasoning text is not exposed; the application only carries opaque context forward where supported.

Official docs: [Reasoning models](https://developers.openai.com/api/docs/guides/reasoning) describes reasoning models and reasoning effort in Responses workflows.

## 7. Use prompt caching

[Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html#prompt-caching-openai) can reduce input costs and latency by reusing matching prefixes of at least 1,024 tokens for `openai.gpt-5.4` and `openai.gpt-5.5`. Caching is automatic. Put stable instructions first and the customer question last. If the question changes, the earlier policy text can still be eligible for reuse.

### 7.1 Compare two requests with the same cache key

Send the same BrightCart policy and question twice. A shared `prompt_cache_key` helps route related requests, but even identical requests can miss the cache. The first request can also hit a cache populated by an earlier run.

Check `usage.input_tokens_details.cached_tokens`, shown here as `cached_input_tokens`. A valid positive count on the second request means a cache hit (`hit`). Zero means a cache miss (`miss`). The comparison reports `warn` if either request fails to complete or the usage data can’t confirm the result.

## 8. Run Background Work

Background mode starts a response asynchronously and lets the application poll for terminal status.

### 8.1 Submit and Poll a Background Response

This section sends `background=true`, stores the response ID, polls while status is queued or in progress, and then prints the final manager summary. Inspect the status history, final status, response ID, and token summary.

## 9. Compact Long-Running Context

Compaction reduces long conversation state into durable facts, open questions, constraints, and next actions. This section documents the application-side compaction pattern as a small JSON object so the concept is clear without adding another live feature path. Inspect which facts are kept and which details are omitted before the next turn.

## 10. Run Operational Smoke Checks

Operational smoke checks are lightweight setup checks, not a load test or service-level measurement. This section sends three short requests, measures local elapsed time, summarizes success rate and token usage, and infers the region from the configured Bedrock base URL. Inspect latency, completion status, sample outputs, and token totals.

## 11. Clean Up and Review Results

Stored responses created by lifecycle, stateful continuation, and background examples are tracked in `STORED_RESPONSE_IDS`. This final step attempts to delete stored responses when cleanup is enabled, then prints the run summary and example-response gallery. Inspect warnings first; they usually identify endpoint configuration, model availability, or feature-support differences.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/91598c2907c417b50952afb17abee706e28a3e19/examples/partners/AWS/openai_models_with_amazon_bedrock.ipynb).
