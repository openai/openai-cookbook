# Trigger a Workspace Agent from the API

Workspace Agents let teams save repeatable work in ChatGPT: instructions, connected context, app actions, approvals, and output format. API triggers let another system start that saved workflow when work begins outside ChatGPT.

In this example, you send one source event, confirm the trigger was accepted, and verify the result in the agent's destination. The API starts the run. The instructions, app permissions, and approval settings control what happens next.

*API-triggered runs are asynchronous. The endpoint queues the run, but it does not return the completed agent response.*

## Run the example locally

Use Python 3.12. From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/chatgpt/workspace_agents/trigger.py).

```bash
cd examples/chatgpt/workspace_agents
python3 trigger.py
python3 test_workspace_agent_trigger.py
```

This preview uses only the standard library. It prints the payload and a delivery summary without saving a file or contacting the agent. Each preview generates a fresh request ID. Here’s one summary.

```json
{
  "request_id": "DEMO-bd2dee2999f0448a8c5bb6b597fe1de8",
  "conversation_key": "workspace-agent-api-demo-DEMO-bd2dee2999f0448a8c5bb6b597fe1de8",
  "idempotency_key": "workspace-agent-api-demo-DEMO-bd2dee2999f0448a8c5bb6b597fe1de8-v1",
  "queued": false,
  "status": null
}
```

## What you will build

By the end, you will have a saved Workspace Agent, an API channel with an `agtch_...` trigger ID, and a Python trigger call that can run live against your agent.

## Prerequisites

Before running the live trigger step, you need:

| You need | Use this doc |
| --- | --- |
| Workspace Agents enabled in a supported ChatGPT workspace, plus permission to create and share agents | [ChatGPT Workspace Agents guide](https://help.openai.com/en/articles/20001143-chatgpt-workspace-agents-for-enterprise-and-business) |
| A saved Workspace Agent with one destination it can write to | [Create and manage Workspace Agents](https://help.openai.com/en/articles/20001143-chatgpt-workspace-agents-for-enterprise-and-business) |
| An API channel on that agent and its `agtch_...` trigger ID | [Trigger workspace agent runs](https://developers.openai.com/workspace-agents/trigger-runs) |
| A Workspace Agent access token with the Workspace Agents scope | [Authenticate with Workspace Agent access tokens](https://developers.openai.com/workspace-agents/authentication) |
| A Python environment that can send HTTPS `POST` requests | This example uses Python's standard library. No OpenAI Platform SDK is required. |

One async detail matters: the HTTP request returns before the agent finishes. The destination can be any connected app or surface the agent can write to, such as a channel, document, email, or ticket.

Check the Help Center for current plan and regional availability.

## Architecture

The source system decides when work starts. The Workspace Agent decides how the saved workflow runs using its instructions, context, apps, and approvals.

<p align="center">
  <img src="../../../images/business-technical-bridge.svg" alt="Flow from source event to backend, API trigger, Workspace Agent, and output" width="80%" />
</p>

*The backend starts the run. The agent follows the saved workflow and writes the result.*

## 1. Write the agent instructions

The API trigger only starts the run. The Workspace Agent instructions tell the agent what to do next.

| Instructions decide | App setup decides |
| --- | --- |
| Which destination to use | Whether the app can access that destination |
| What output to write | Whether the write action is available |
| Whether to act immediately or ask first | Whether approval is required before writing |

For this demo, the instructions should be narrow: read the source event, write one update to the destination, and include the request ID so you can verify it.

<p align="center">
  <img src="../../../images/agent_instructions.png" alt="Workspace Agent builder showing channels, connected apps, files, and instructions" width="80%" />
</p>

*Use the instructions section to make the destination, write behavior, and approval expectations clear.*

```text
Create a Workspace Agent that writes API-triggered updates to the configured destination.

When the agent receives an API-triggered run:
1. Find the request ID, source system, output destination, and update text in the input.
2. Write one short update to that destination if the connected app allows it.
3. Start the update with: Workspace Agent API demo received: <Request ID>
4. Include the source system, submitted timestamp, and update text if present.
5. After the write succeeds, stop.

Use the exact destination named in the input or saved in these instructions.
Do not assume the API-triggered run has a current chat, channel, thread, or document context.
If write approval is required, request approval. If the destination is unavailable, say that the output destination could not be reached.
```

Test the exact behavior in Preview before adding the API trigger. Paste a sample message with a request ID, destination, and update text. If Preview cannot write to the destination, the API trigger will not either.

## 2. Connect one output destination

Choose one low-risk destination the agent can write to: a channel, document, email, ticket, or another connected app. Configure the app connection and decide whether writes should require approval before testing the API trigger.

Auto-approved writes are useful for low-risk demo destinations. Riskier writes should stay approval-gated.

| Auth model | Use it when | Watch for |
| --- | --- | --- |
| End-user account | Each person running the agent should use their own app permissions | API-triggered workflows may need the caller to have the right app access |
| Agent-owned account | The workflow needs a consistent shared connection, such as a team channel, shared document, or shared inbox | Use a service account when possible. Avoid personal accounts unless you understand the risk |

## 3. Add an API channel

Open the agent in the Workspace Agent builder. Add an API channel, save the agent, copy the trigger ID, and confirm the ID starts with `agtch_`.

Share the agent with the user whose access token will call the API. The trigger ID goes in the API path. It is different from the agent name.

<p align="center">
  <img src="../../../images/api_channel.png" alt="API channel with trigger ID" width="80%" />
</p>

*Use this API channel ID in the trigger endpoint.*

## 4. Configure the live call

You need two values:

| Value | Where it comes from |
| --- | --- |
| API trigger ID | The agent's API channel. It starts with `agtch_...`. |
| Workspace Agent access token | ChatGPT `Admin > Access tokens`, with the Workspace Agents scope. |

Use a Workspace Agent access token for `https://api.chatgpt.com`, not an OpenAI Platform API key. The token owner must be able to run the shared agent, or the API returns `403 Forbidden`.

<p align="center">
  <img src="../../../images/access_token.png" alt="Access token settings with Workspace Agents scope" width="80%" />
</p>

*Store the token as a secret. Do not paste it into example code.*

Export `WORKSPACE_AGENT_TRIGGER_ID` and `WORKSPACE_AGENT_ACCESS_TOKEN` securely. To name a specific destination, set `WORKSPACE_AGENT_OUTPUT_DESTINATION` before saving the event. Use a trusted event file and a test destination. The agent may write there and consume workspace credits.

## 5. Send one source event

Once you’ve chosen the destination, save a new event from the same directory. The script refuses to overwrite an existing file.

```bash
python3 trigger.py --save event.json
python3 trigger.py --event event.json
```

Check the `Output destination` line in `input` and compare the two summaries. Both should have the same request ID, conversation key, and idempotency key. Changing `WORKSPACE_AGENT_OUTPUT_DESTINATION` later leaves the saved event unchanged. If the destination is wrong, save a fresh event under a new filename and use that file in step 6.

Here’s how the script maps a saved request ID to the conversation in the JSON body and the retry key in the `Idempotency-Key` header. You can run this snippet offline alongside `trigger.py`.

```python
import json
from pathlib import Path

from trigger import build_backend_trigger_request

event = json.loads(Path("event.json").read_text(encoding="utf-8"))
request = build_backend_trigger_request(event)
print(request["payload"]["conversation_key"])
print(request["idempotency_key"])
```

Map the source event into plain text before calling the trigger endpoint. The API passes the event to the agent. The agent's saved instructions, app permissions, and approval settings control the write.

Keep the conversation key stable for updates that belong in one conversation. Give each distinct event its own idempotency key and reuse it only for retries of that event. The demo derives both keys from `request_id`. To group distinct events in a single conversation, use a separate conversation identifier in your backend.

## 6. Trigger the agent from the API

Endpoint:

```http
POST https://api.chatgpt.com/v1/workspace_agents/{id}/trigger
```

Required and recommended request fields:

| Location | Field | Required | Description |
| --- | --- | --- | --- |
| Path | `id` | Yes | API trigger ID from the agent's API channel, in `agtch_...` format |
| Header | `Authorization` | Yes | Bearer credential using the Workspace Agent access token |
| Header | `Content-Type` | Yes | Use `application/json` |
| Header | `Idempotency-Key` | Recommended | Stable key for retrying the same source event |
| Body | `input` | Yes | Message text passed to the agent as trigger input |
| Body | `conversation_key` | No | Caller-defined stable ID for continuing the same agent conversation |

```bash
python3 trigger.py --event event.json --live
```

A `202 Accepted` confirms queuing. The conversation link is optional. If delivery is uncertain, rerun the same command with the same unmodified file. For a new event, use `--save` with a new filename.

## 7. Adapt the call for a backend worker

The live call above is the minimal test. The `handle_source_event` helper wraps the same request shape for a backend worker, scheduled job, or workflow engine.

If the worker times out, the API may already have queued the event. Retry with the original event, `conversation_key`, and `Idempotency-Key` so the retry cannot start a second run.

Calling `delivery_action(event)` sends the saved event to the live agent, which may write to the destination and consume credits. Check for `None` before testing for rejection.

```python
from trigger import handle_source_event


def delivery_action(event):
    result = handle_source_event(event, live=True)
    if result["queued"] is None:
        return "Keep the original event for retry"
    if result["queued"]:
        return "Verify the destination"
    return f"Check the rejection (HTTP {result['status']})"
```

For a live call, use `queued` to decide what to do next.

| `queued` | What the worker received | Next step |
|---|---|---|
| `True` | HTTP 202 | Check the destination for the result. |
| `False` | A documented rejection (401, 403, 404, or 409) | Check the status and error code before retrying. |
| `None` | No reply or an unexpected status | Keep the same key for any retry. |

In production, log the source request ID, trigger ID, idempotency key, timestamp, and HTTP status. Do not log the access token or sensitive request details.

## 8. Verify the destination action

The API does not return the completed response, so verify the action in the agent's destination. Check the exact destination named in the trigger input or saved in the agent instructions.

<p align="center">
  <img src="../../../images/api-trigger-check.svg" alt="The API queues the trigger and returns a conversation link. Check the destination for the finished result." width="80%" />
</p>

*The HTTP response tells you the trigger was received. Verify the actual work in the destination.*

Search the destination for the request ID printed by the live command. The update should begin like this, with the ID from your saved event.

```text
Workspace Agent API demo received: DEMO-2f41897292884411b5a9be271248f092
```

At that point, the end-to-end path is working: trigger, token, sharing, instructions, app permissions, and approval behavior.

If the trigger succeeds but no output appears, check these first:

| Check | What to verify |
| --- | --- |
| Preview | Paste the exact `input` text printed by the preview and confirm the agent writes to the destination |
| Destination | Set `WORKSPACE_AGENT_OUTPUT_DESTINATION` to the exact destination name before saving the event |
| Permissions | Confirm the connected app can write to that destination during API-triggered runs |
| Approval | Confirm the write action is auto-approved if the demo should write automatically |
| Access | Confirm the token owner can run the agent and the saved API channel is active |

For a backend integration, map your event to the fields in `new_event()` and pass it to `handle_source_event()`. The API call stays the same. The agent owner updates the instructions, destination, and approval behavior in ChatGPT.

Before rollout, run a small test matrix:

| Test | Expected result |
| --- | --- |
| Happy path | Agent writes `Workspace Agent API demo received: <request_id>` to the configured destination |
| Missing request ID | The backend rejects the event before sending it to the agent |
| Duplicate retry with same idempotency key | API returns the original accepted outcome instead of enqueueing a second trigger event |
| Token from unshared user | API returns `403 Forbidden` |
| Wrong trigger ID | API returns `404 Not Found` |
| Agent or destination not runnable | API returns `409 Conflict` |

## Error handling

The trigger endpoint can return:

| Status | What it means | What to do |
| --- | --- | --- |
| `202 Accepted` | Request accepted for processing | Verify the result in the configured destination |
| `401 Unauthorized` | Token is missing, expired, revoked, invalid, or the wrong credential type | Create a ChatGPT Workspace Agent access token from `Admin > Access tokens` with the Workspace Agents scope. Do not use an OpenAI Platform API key |
| `403 Forbidden` | The token is valid but cannot trigger this agent | Share the agent with the caller or use a token from an allowed user |
| `404 Not Found` | The trigger ID does not exist or is not visible to the caller | Confirm the `agtch_` ID from the API channel |
| `409 Conflict` | The workspace may lack credits, or the agent or channel may be unable to run | For `insufficient_workspace_credits`, ask an admin to check the balance and spending settings. Otherwise, check the agent and channel |
| `202 Accepted`, but no output appears | The event is queued and the run may still be in progress | Open the conversation to check progress. If the run has finished, check destination permissions and write-approval settings |

For transient network failures, retry with the same `Idempotency-Key` for the same source event. For a different source event, generate a new idempotency key.

## Production checklist

Before expanding beyond a pilot, lock down four things:

| Area | Check |
| --- | --- |
| Auth | Store and rotate the access token. Use a token owner that makes run attribution clear. |
| Access | Share the agent only with allowed users or groups. Confirm the connected app can write to the destination. |
| Behavior | Make destination, output format, and approval behavior explicit in the agent instructions. |
| Operations | Include source event IDs, monitor non-202 responses, and watch for missing output. |

Auto-approve only low-risk writes. Keep sensitive writes approval-gated until the workflow is reviewed with the business owner.

## When to use this pattern

Use API triggers when a business-owned Workspace Agent should do the work, but another system starts it.

| Use this pattern when | Use another approach when |
| --- | --- |
| A non-technical owner should maintain the workflow instructions. | The caller needs the completed answer in the HTTP response. |
| Work starts from a form, ticket, CRM record, scheduled job, or backend event. | The source system needs low-latency synchronous behavior. |
| The result can be written to a connected app, channel, document, or email. | There is no durable destination for the agent output. |
| Instructions and approval settings can safely control the write behavior. | The workflow is high-impact and lacks review, audit, or rollback paths. |

That is the ownership split: business teams refine the agent in ChatGPT, while engineering keeps the source-system trigger stable.

## Adapt this pattern

Use the same pattern when work starts outside ChatGPT but should run through a reusable Workspace Agent:

| Workflow | Source event | Agent output |
| --- | --- | --- |
| Meeting follow-up | Meeting recording or transcript is ready | Action items and follow-up draft |
| Calendar-driven prep | Google Calendar event or upcoming-meeting schedule is found | Briefing document or prep summary |
| Inbound lead qualification | CRM lead or form submission | Account summary and sales task |
| Support escalation | High-priority ticket is created | Escalation summary and next steps |
| Employee support | Helpdesk ticket is opened | Triage answer or escalation route |
| Weekly reporting | Scheduled job finds new records | Summary document or team update |

Start with one narrow workflow, one clear source event, and one output destination. After the agent behaves consistently, add more destinations, richer context, or additional approval-gated actions.

## Further reading

- [Building workspace agents in ChatGPT to complete repeatable, end-to-end work](https://developers.openai.com/cookbook/articles/chatgpt-agents-sales-meeting-prep)
- [ChatGPT Workspace Agents for Enterprise and Business](https://help.openai.com/en/articles/20001143-chatgpt-workspace-agents-for-enterprise-and-business)
- [Trigger workspace agent runs](https://developers.openai.com/workspace-agents/trigger-runs)
- [Authenticate with Workspace Agent access tokens](https://developers.openai.com/workspace-agents/authentication)

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/chatgpt/workspace_agents/workspace-agents-api-trigger.ipynb).
