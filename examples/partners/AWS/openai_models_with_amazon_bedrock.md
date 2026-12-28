# Getting started with OpenAI models on Amazon Bedrock

Maya wants to know why BrightCart hasn’t delivered her replacement desk. The order system shows no movement for 36 hours. Can the assistant explain the delay without guessing what happened?

Start with a local order lookup. Then follow the same case through the Responses API on Amazon Bedrock. You’ll see where a text-only reply goes wrong, how to check a structured ticket and how to pass the order record back to the model.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/partners/AWS/bedrock_responses.py).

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

Use a development account and synthetic inputs. Set `AWS_BEARER_TOKEN_BEDROCK` through a secret manager and choose a model available to your account in the selected AWS Region. The full live run makes multiple billable requests, stores responses and starts a background job. It attempts to delete tracked responses on exit. Review the cleanup table in step 8 for failures.

From `examples/partners/AWS`, run the full example only if you want to exercise all the live features.

```bash
AWS_REGION=us-west-2 BEDROCK_MODEL=openai.gpt-5.4 uv run --python 3.12 --locked --group bedrock bedrock_responses.py --live
```

The excerpts below show individual steps and reuse the imports from the offline lookup. Each call to Bedrock can incur additional charges. The saved live results come from the [original notebook](https://github.com/openai/openai-cookbook/blob/91598c2907c417b50952afb17abee706e28a3e19/examples/partners/AWS/openai_models_with_amazon_bedrock.ipynb) and may differ from your run.

### Check the endpoint with one request

The script uses the regional Bedrock Mantle endpoint. Model discovery is optional. An explicit `BEDROCK_MODEL` takes precedence even when the endpoint doesn’t return a model list. This shorter example uses the same defaults and sends only the preflight request.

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

The script stops if the preflight fails or returns no text. Check the Region, token and model access before retrying. The error summary includes the status code, request ID and whether the error is retryable. The script defaults to zero retries. Set `BEDROCK_MAX_RETRIES` to limit retries for transient failures.

## 2. Compare a raw request with the SDK

Here’s the HTTP body the script posts to `/openai/v1/responses`. The helper adds the bearer token in the authorization header and disables redirects. Keep the token out of logs and shell arguments.

```json
{
  "model": "openai.gpt-5.4",
  "input": "BrightCart customer Maya asks why replacement order ORDER-8831 is delayed. Write two labeled plain-text lines for the support agent. Do not use leading hyphens or bold text.",
  "max_output_tokens": 1024,
  "store": false
}
```

The saved reply included this sentence.

> I’m sorry, Maya — your replacement order ORDER-8831 is delayed because the carrier reported a temporary transit hold at the regional sorting facility.

The prompt gave the model no carrier information. The “temporary transit hold” is unsupported. Step 4 shows how to supply the actual scan.

For raw JSON, collect the `output_text` parts from message items. A response can contain reasoning or tool calls before the message. With the SDK, `response.output_text` collects the text for you.

```python
def read_text(body):
    return "".join(
        part["text"]
        for item in body["output"]
        for part in item.get("content", [])
        if part["type"] == "output_text"
    )
```

The SDK examples also compare `text.verbosity` settings for the same policy question. Verbosity controls the detail in the answer. [Reasoning effort](https://developers.openai.com/api/docs/guides/reasoning) controls how much reasoning the model performs. The script reports reasoning tokens and the returned service tier separately.

## 3. Validate a structured ticket

The live example sends Maya’s ticket with a strict seven-field schema. Here’s the request pattern from `structured_output`. Pass the full `support_triage_schema` defined in that function and the ticket text. All properties are required and extra properties are disallowed.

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
```

The schema also requires `customer_sentiment` and `summary`. The application checks that `ticket_id` matches `TICKET-7429` and `required_actions` is a list with at least two entries. Here are selected fields and the first two actions from the saved response.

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

For a more flexible handoff, the script uses `text={"format": {"type": "json_object"}}` and asks for JSON in the prompt. The application then checks for `customer_name`, `order_id`, `issue_summary`, `next_step` and `metrics_to_watch` itself.

## 4. Give the model the order record

The model proposes a function name and arguments. The application decides which calls to execute. The script registers `get_order_status` and `get_customer_profile` but exposes only the order lookup for this request. Here’s a shorter version of the single-call path that stops if the model requests anything unexpected.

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
    model=model, input=question + items + [tool_output], store=False
)
print(answer.output_text)
```

Keep the original output items and the matching `call_id` when sending the tool result back. The lookup reports a 36-hour gap. BrightCart’s sample policy requires a delay exceeding 48 hours and agent approval for a concession. Check that the reply avoids promising an immediate concession or claiming a cause for the delay.

The full script also handles endpoints that reject `tool_choice="required"`. It retries with `auto` and uses a local lookup if no function call comes back.

### Check whether both lookups ran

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

The custom tool example makes a similar distinction. `normalize_support_note` accepts free-form text. If the response contains ordinary text instead of a `custom_tool_call`, the script shows the application’s local normalization separately.

## 5. Read a PDF in one request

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

## 6. Continue a conversation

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

If your application owns the history, send the relevant messages with `store=False`. Where supported, `include=["reasoning.encrypted_content"]` lets you carry opaque reasoning items forward with the other response items. Avoid logging their contents.

For long histories, the script also shows a compact case note. It keeps the order ID, stale scan, approval requirement and next action. The example records this as `documented` because the application supplies the note without calling a compaction endpoint.

## 7. Measure prompt cache reuse

[Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html#prompt-caching-openai) can reuse matching prefixes of at least 1,024 tokens for `openai.gpt-5.4` and `openai.gpt-5.5`. Put the stable policy first and the changing question last. Both requests use `prompt_cache_key="brightcart-support-policy-v1"`. The script selects `in_memory` retention for GPT-5.4 and `24h` for GPT-5.5 and later.

The response summary labels `usage.input_tokens_details.cached_tokens` as `cached_input_tokens`. The saved run used the same input twice.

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

A cache key helps route similar requests. A hit still depends on actual reuse. A valid positive count on the second request means `hit` even if the first request also hit the cache. Missing or inconsistent usage can produce `warn`.

## 8. Poll background work and verify cleanup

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

By default, the script then sends three short prompts to measure response times. Set `BEDROCK_RESPONSIVENESS_CHECK=0` before starting the script to skip these extra calls. Three samples can help diagnose setup problems but can’t establish a latency target.

In `finally` the script attempts to delete each tracked response from the retrieval, continuation and background examples. Check the **Stored response cleanup** table for `deleted`. If cleanup failed or you disabled it with `BEDROCK_CLEANUP_STORED_RESPONSES=0`, use the recorded IDs to review and remove any remaining test responses. The script exits with a nonzero status for `warn` entries in the run summary. A cache `miss` alone is an acceptable result.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/91598c2907c417b50952afb17abee706e28a3e19/examples/partners/AWS/openai_models_with_amazon_bedrock.ipynb).
