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

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, switch to the [AWS directory](https://github.com/openai/openai-cookbook/tree/main/examples/partners/AWS) and run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/bedrock_responses.py).

```bash
cd examples/partners/AWS
uv run --python 3.12 --locked --group bedrock bedrock_responses.py
```

The offline run needs no credentials. It prints a `function_call_output` and the byte count for a small PDF. The `output` field is a JSON string. To read it, run this snippet alongside `bedrock_responses.py` in the same `bedrock` environment.

```python
import json

from bedrock_responses import dispatch_tool_call, make_simple_pdf

call = {
    "name": "get_order_status",
    "arguments": json.dumps({"order_id": "ORDER-8831"}),
    "call_id": "demo",
}
result = dispatch_tool_call(call)
order = json.loads(result["output"])
print(result["type"], result["call_id"])
print(order["status"], order["carrier_scan"])
print("Local PDF size:", len(make_simple_pdf(["BrightCart", "ORDER-8831"])))
```

```text
function_call_output demo
delayed No movement for 36 hours at Denver sort center
Local PDF size: 610
```

The promised delivery date changes with the day you run the script. A stale scan alone can’t explain the delay.

## 1. Configure Amazon Bedrock

The live tour makes multiple billable calls, creates stored responses and starts a background task. It attempts to delete tracked responses on exit. Review the cleanup table for failures. Use a development account and synthetic inputs.

Set `AWS_BEARER_TOKEN_BEDROCK` through your secret manager. The script builds the regional Bedrock Mantle endpoint from `AWS_REGION`. Pick a model available to your account in that region. For example, run the following from the same directory.

```bash
AWS_REGION=us-west-2 BEDROCK_MODEL=openai.gpt-5.4 uv run --python 3.12 --locked --group bedrock bedrock_responses.py --live
```

The script prints each request shape and its result. It stops on a failed preflight. After cleanup, any warning in the summary makes the script exit with a nonzero status. A reported cache miss is a valid result. Set `BEDROCK_RESPONSIVENESS_CHECK=0` to skip the additional latency measurements.

The Python examples below share imports and variables. Run the offline lookup first. Calls to Bedrock in the following examples incur additional charges if you run them separately. The saved results come from the [original notebook](https://github.com/openai/openai-cookbook/blob/91598c2907c417b50952afb17abee706e28a3e19/examples/partners/AWS/openai_models_with_amazon_bedrock.ipynb) and may differ from your run.

### 1.1 Discover available models

The script uses the regional Bedrock Mantle endpoint. Model discovery is optional. An explicit `BEDROCK_MODEL` takes precedence even when the endpoint doesn’t return a model list. Without an explicit model ID, the script prefers `openai.gpt-5.4` when available.

### 1.2 Review the helper functions

The script uses `response_items` to convert SDK output to dictionaries, `output_text` to read message text and `summarize_response` to collect status, item types and token counts. It tracks stored response IDs for cleanup.

### 1.3 Verify the endpoint

The first Responses request asks for a short reply with `store=False`. Here’s how to send just the preflight using the SDK. This excerpt uses the script’s default model if `BEDROCK_MODEL` is unset.

```python
import os
import re

from openai import OpenAI

from bedrock_responses import response_items, validate_support_triage

region = os.getenv("AWS_REGION", "us-west-2")
if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]+", region):
    raise ValueError("Invalid AWS region")
base_url = f"https://bedrock-mantle.{region}.api.aws/openai/v1"
model = os.getenv("BEDROCK_MODEL", "openai.gpt-5.4")
client = OpenAI(
    api_key=os.environ["AWS_BEARER_TOKEN_BEDROCK"],
    base_url=base_url,
    max_retries=0,
    timeout=60,
)
response = client.responses.create(
    model=model, input="Reply with exactly: ok", max_output_tokens=1024, store=False
)
print(response.status, response.output_text.strip())
```

```text
completed ok
```

### 1.4 Normalize API errors

The script stops if the preflight fails or returns no text. Check the Region, token and model access before retrying. The error summary includes the status code, request ID and whether the error is retryable. The script defaults to zero retries. Set `BEDROCK_MAX_RETRIES` to limit retries for transient failures.

## 2. Make Your First Responses Requests

This section shows the Responses request surface from two angles. First, you inspect and run a raw HTTPS request so the endpoint, headers, and JSON body are visible. Then you use the OpenAI SDK for the same kind of application workflow, which is the path most production code should prefer once configuration is correct.

### 2.1 Inspect the Raw HTTPS Request Shape

Here’s the HTTP body the script posts to `/openai/v1/responses`. The helper adds the bearer token in the authorization header and disables redirects. Keep the token out of logs and shell arguments.

```json
{
  "model": "openai.gpt-5.4",
  "input": "BrightCart customer Maya asks why replacement order ORDER-8831 is delayed. Write two labeled plain-text lines for the support agent. Do not use leading hyphens or bold text.",
  "max_output_tokens": 1024,
  "store": false
}
```

### 2.2 Send the Raw HTTPS Request

For raw JSON, collect the `output_text` parts from message items. A response can contain reasoning or tool calls before the message. With the SDK, `response.output_text` collects the text for you.

```python
def read_text(body):
    return "".join(
        part["text"]
        for item in body["output"]
        for part in item.get("content") or []
        if part["type"] == "output_text"
    )
```

The saved reply included this sentence.

> I’m sorry, Maya — your replacement order ORDER-8831 is delayed because the carrier reported a temporary transit hold at the regional sorting facility.

The prompt gave the model no carrier information. The “temporary transit hold” is unsupported. Step 4 shows how to supply the actual scan.

### 2.3 Use the OpenAI SDK

The SDK request asks for a three-sentence overview of a BrightCart support assistant. It uses `client.responses.create` with `reasoning={"effort": "low"}`. Read the text from `response.output_text` and the token counts from `response.usage`. In the saved SDK example, a reasoning item preceded the message.

```text
output_item_types  ['reasoning', 'message']
input_tokens       177
output_tokens      129
total_tokens       306
```

### 2.4 Create and Retrieve a Response

The lifecycle example sets `store=True`, records the response ID for cleanup and passes the ID to `client.responses.retrieve`. Compare the text and usage with the original response. Step 6.1 shows how to use the stored ID in a follow-up turn.

### 2.5 Add Reasoning Effort, Service Tier, and Prompt Cache Parameters

Model controls travel alongside the normal input. This request combines `reasoning.effort`, `service_tier`, `prompt_cache_key`, and `prompt_cache_retention` so you can see how operational controls and prompt-cache metadata appear in the same response schema as ordinary text output.

This short request shows where to find cache usage. Section 7 compares two requests to check for reuse.

The script selects `prompt_cache_retention` from the model ID. It uses `in_memory` for `openai.gpt-5.4` and `24h` for `openai.gpt-5.5`, which requires extended prompt caching.

## 3. Generate Structured JSON

Structured JSON turns model output into data that application code can parse, validate, and route. This section compares strict schema-constrained output with lighter JSON mode. Use Structured Outputs when your application needs a contract; use JSON mode when valid JSON is enough but the exact schema can remain flexible.

### 3.1 Define the Structured Output Schema

The live example sends Maya’s ticket with a strict seven-field schema. As in `structured_output`, require all seven properties and disallow extra fields.

```python
fields = {
    "ticket_id": {"type": "string"},
    "category": {
        "type": "string",
        "enum": ["delivery_delay", "return_exchange", "damaged_item", "billing", "account"],
    },
    "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
    "customer_sentiment": {"type": "string"},
    "summary": {"type": "string"},
    "required_actions": {"type": "array", "items": {"type": "string"}, "minItems": 2},
    "escalation_needed": {"type": "boolean"},
}
support_triage_schema = {
    "type": "object",
    "properties": fields,
    "required": list(fields),
    "additionalProperties": False,
}
```

### 3.2 Validate Schema-Constrained Output

Pass the schema in `text.format`, parse the response and check the result against the ticket.

```python
def triage(ticket, support_triage_schema):
    response = client.responses.create(
        model=model,
        input=ticket,
        text={
            "format": {
                "type": "json_schema",
                "name": "support_ticket_triage",
                "strict": True,
                "schema": support_triage_schema,
            }
        },
        max_output_tokens=1024,
        store=False,
    )
    return validate_support_triage(json.loads(response.output_text))


ticket = (
    "Support ticket TICKET-7429: Maya Chen says ORDER-8831 is a replacement for a damaged standing desk. "
    "The replacement is two days late, the carrier scan has not moved, and she needs the desk before Monday. "
    "She asks for a supervisor callback and refund options. Triage this ticket for the next support agent."
)
print(triage(ticket, support_triage_schema))
```

The application checks that `ticket_id` matches `TICKET-7429` and `required_actions` is a list with at least two entries. Here are selected fields and the first two actions from the saved response.

```json
{
  "ticket_id": "TICKET-7429",
  "category": "delivery_delay",
  "priority": "urgent",
  "required_actions": [
    "Review ORDER-8831 shipment status and confirm last carrier scan/update.",
    "Contact carrier or open a trace/escalation for stalled tracking."
  ],
  "escalation_needed": true
}
```

Try passing a copy with an empty `required_actions` list to `validate_support_triage`. It raises `ValueError: required_actions should contain at least two actions.`

### 3.3 Use JSON Mode

For a more flexible handoff, the script uses `text={"format": {"type": "json_object"}}` and asks for JSON in the prompt. The application then checks for `customer_name`, `order_id`, `issue_summary`, `next_step` and `metrics_to_watch` itself.

### 3.4 Control Verbosity from Reasoning Effort

The SDK examples also compare `text.verbosity` settings for the same policy question. Verbosity controls the detail in the answer. [Reasoning effort](https://developers.openai.com/api/docs/guides/reasoning) controls how much reasoning the model performs. The script reports reasoning tokens and the returned service tier separately.

## 4. Add Application-Managed Tools

Function calling lets the model ask your application for data or actions, but your code remains responsible for executing tools and returning results. This section defines local BrightCart tools, then walks through a single function call, multiple independent calls, and a custom text tool. The examples keep tool outputs deterministic so the request loop is easy to inspect.

### 4.1 Define Local Tool Schemas and Functions

The script defines `get_order_status` and `get_customer_profile` for synthetic data. The order lookup requires one string, `order_id`. Set `strict=True` and disallow additional properties so the model can request only the defined arguments.

### 4.2 Call a Function Tool

The model proposes a function name and arguments. The application decides which calls to execute. This request exposes only the order lookup. Here’s a shorter version of the single-call path that stops if the model requests anything unexpected.

```python
tools = [
    {
        "type": "function",
        "name": "get_order_status",
        "description": "Look up a sample BrightCart order status.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "strict": True,
    }
]
question = [
    {"role": "user", "content": "Check ORDER-8831 and suggest the next action."}
]
plan = client.responses.create(
    model=model, input=question, tools=tools, tool_choice="required", store=False
)
items = response_items(plan)
calls = [item for item in items if item["type"] == "function_call"]
if len(calls) != 1 or calls[0]["name"] != "get_order_status":
    raise ValueError("Expected one order lookup")
if json.loads(calls[0]["arguments"]) != {"order_id": "ORDER-8831"}:
    raise ValueError("Unexpected order")

tool_output = dispatch_tool_call(calls[0])
answer = client.responses.create(
    model=model, input=question + items + [tool_output], tools=tools, store=False
)
print(answer.output_text)
```

Keep the original output items and the matching `call_id` when sending the tool result back. The lookup reports a 36-hour gap. BrightCart’s sample policy requires a delay exceeding 48 hours and agent approval for a concession. Check that the reply avoids promising an immediate concession or claiming a cause for the delay.

The full script also handles endpoints that reject `tool_choice="required"`. It retries with `auto` and uses a local lookup if no function call comes back.

### 4.3 Handle Multiple Tool Calls

With `parallel_tool_calls=True`, the next example requests `ORDER-8831` and `ORDER-2044`. Here’s what the model actually requested in the saved run.

```json
{
  "tool_call_count": 1,
  "order_ids": [
    "ORDER-8831"
  ]
}
```

Only one call came back. The script looked up both orders locally and supplied the records to the model. A final comparison can be correct even when the model skipped a call. Check the returned IDs before counting this as a successful parallel request.

### 4.4 Use a Custom Text Tool

The custom tool example makes a similar distinction. `normalize_support_note` accepts free-form text. If the response contains ordinary text instead of a `custom_tool_call`, the script shows the application’s local normalization separately.

## 5. Send Direct File Input

Direct file input is separate from application-managed tools. A file can be included in the current Responses request as an `input_file` item alongside text instructions, which is useful when the model should read the file for this turn without setting up a retrieval index.

### 5.1 Attach a PDF as `input_file`

The live example generates a transcript for `TICKET-7429` in memory. To attach it, encode the PDF and put the file and question in the same user message. This helper takes the transcript lines from `direct_file` in the script.

```python
import base64

from bedrock_responses import check_transcript


def extract_ticket(file_lines):
    pdf_data = base64.b64encode(make_simple_pdf(file_lines)).decode("ascii")
    content = [
        {
            "type": "input_file",
            "filename": "brightcart-support-transcript.pdf",
            "file_data": f"data:application/pdf;base64,{pdf_data}",
        },
        {
            "type": "input_text",
            "text": (
                "Return JSON with ticket_id, customer, order_id, product, issue, "
                "requested_resolution, and policy_options. Use exact values from the PDF."
            ),
        },
    ]
    result = client.responses.create(
        model=model,
        input=[{"role": "user", "content": content}],
        text={"format": {"type": "json_object"}},
        store=False,
    )
    check_transcript(result.output_text)


file_lines = [
    "BrightCart support transcript",
    "Ticket: TICKET-7429",
    "Customer: Maya Chen",
    "Order: ORDER-8831",
    "Product: Standing desk replacement",
    "Issue: Replacement for a damaged item is delayed and carrier scan has not moved",
    "Customer request: Supervisor callback and refund options",
    "Policy options: expedited replacement or 15% concession with agent approval after 48-hour delay",
]
extract_ticket(file_lines)
```

The saved extraction returned the following fields.

```json
{
  "ticket_id": "TICKET-7429",
  "customer": "Maya Chen",
  "order_id": "ORDER-8831",
  "product": "Standing desk replacement",
  "issue": "Replacement for a damaged item is delayed and carrier scan has not moved",
  "requested_resolution": "Supervisor callback and refund options",
  "policy_options": "expedited replacement or 15% concession with agent approval after 48-hour delay"
}
```

`check_transcript` compares the first four fields with known values, ignoring case and surrounding whitespace. It checks only that the last three are populated. Compare the extracted policy with the source before offering a remedy.

## 6. Manage Conversation State

Conversation state determines how follow-up turns receive prior context. The Responses API supports stored continuation with `previous_response_id`, and applications can also manage state themselves by resending relevant input history. This section compares both patterns, then shows encrypted reasoning context where supported.

### 6.1 Continue with `previous_response_id`

The state example starts a separate ticket, `TICKET-4812`. The first request stores the case. The second passes its ID and a follow-up question. If you run this abbreviated example separately, it deletes the stored response in `finally`.

```python
seed = client.responses.create(
    model=model,
    input="Maya Chen opened TICKET-4812 for delayed order ORDER-8831.",
    store=True,
)
try:
    saved = client.responses.retrieve(seed.id)
    followup = client.responses.create(
        model=model,
        previous_response_id=saved.id,
        input="Return the ticket ID, order ID and customer name.",
        store=False,
    )
    print(followup.output_text)
finally:
    client.responses.delete(seed.id)
```

The saved reply to the longer follow-up in the script began with these three lines.

```text
Ticket ID: TICKET-4812
Order ID: ORDER-8831
Customer Name: Maya Chen
```

### 6.2 Rebuild Stateless Context

Stateless continuation means the application sends the relevant history on every request. This is a good fit when your product already owns conversation storage, retention policy, or audit requirements. This section sends a short chat history plus a new handoff instruction and prints the summary and token usage.

### 6.3 Carry Encrypted Reasoning Context

Where supported, `include=["reasoning.encrypted_content"]` lets you carry opaque reasoning items forward with the other response items. The application resends those items on the next request. Avoid logging their contents.

## 7. Use prompt caching

[Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html#prompt-caching-openai) can reduce input costs and latency by reusing matching prefixes of at least 1,024 tokens for `openai.gpt-5.4` and `openai.gpt-5.5`. Caching is automatic. Put stable instructions first and the customer question last. If the question changes, the earlier policy text can still be eligible for reuse.

### 7.1 Compare two requests with the same cache key

Send the same BrightCart policy and question twice. A shared `prompt_cache_key` helps route related requests, but even identical requests can miss the cache. The first request can also hit a cache populated by an earlier run.

The response summary reads `cached_tokens` from `usage.input_tokens_details` and labels it `cached_input_tokens`. The saved run used the same input twice.

| Request | Input tokens | Cached input tokens | Output tokens |
| --- | ---: | ---: | ---: |
| First | 3,970 | 0 | 66 |
| Second | 3,970 | 0 | 48 |

You can check how the script classifies those counts offline.

```python
from bedrock_responses import describe_cache_reuse

first = {"status": "completed", "input_tokens": 3970, "cached_input_tokens": 0}
second = dict(first)
print(describe_cache_reuse(first, second)[1])
```

```text
Cache miss. The second request reused no input tokens despite the identical prefix.
```

A valid positive count on the second request means `hit` even if the first request also hit the cache. Missing or inconsistent usage can produce `warn`.

## 8. Run Background Work

Background mode starts a response asynchronously and lets the application poll for terminal status.

### 8.1 Submit and Poll a Background Response

The backlog summary runs with `background=True` and `store=True`. The script records the response ID immediately and polls at two-second intervals up to 15 times. This excerpt uses the script’s retrieval helper and stops polling as soon as the status leaves the active states.

```python
import time


def poll(response, retrieve_response):
    history = [response.status]
    for _ in range(15):
        if response.status not in {"queued", "in_progress"}:
            break
        time.sleep(2)
        response = retrieve_response(response.id)
        history.append(response.status)
    return response, history
```

The original run recorded this status history.

```json
["in_progress", "completed"]
```

If the last status is still `queued` or `in_progress`, the polling window ended before the job finished. Check the final status and returned text before using the summary.

## 9. Compact Long-Running Context

For long histories, the script also shows a compact case note. It keeps the order ID, stale scan, approval requirement and next action. The example records this as `documented` because the application supplies the note without calling a compaction endpoint.

## 10. Run Operational Smoke Checks

By default, the script then sends three short prompts to measure response times. Set `BEDROCK_RESPONSIVENESS_CHECK=0` before starting the script to skip these extra calls. Three samples can help diagnose setup problems but can’t establish a latency target.

## 11. Clean Up and Review Results

In `finally` the script attempts to delete each tracked response from the retrieval, continuation and background examples. Check the **Stored response cleanup** table for `deleted`. If cleanup failed or you disabled it with `BEDROCK_CLEANUP_STORED_RESPONSES=0`, use the recorded IDs to review and remove any remaining test responses. The script exits with a nonzero status for `warn` entries in the run summary. A cache `miss` alone is an acceptable result.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/91598c2907c417b50952afb17abee706e28a3e19/examples/partners/AWS/openai_models_with_amazon_bedrock.ipynb).
