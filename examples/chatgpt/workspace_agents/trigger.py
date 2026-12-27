"""Preview a Workspace Agent event or explicitly send it to ChatGPT."""

import argparse
import json
import os
import re
import textwrap
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from uuid import uuid4


def read_env(name: str, default: str = "") -> tuple[str, str]:
    value = os.environ.get(name, "").strip()
    if value:
        return value, "environment"
    return default, "default" if default else "missing"


TRIGGER_ID, trigger_id_source = read_env("WORKSPACE_AGENT_TRIGGER_ID")
ACCESS_TOKEN, access_token_source = read_env("WORKSPACE_AGENT_ACCESS_TOKEN")
OUTPUT_DESTINATION, output_destination_source = read_env(
    "WORKSPACE_AGENT_OUTPUT_DESTINATION",
    "the agent's configured destination",
)
API_BASE = "https://api.chatgpt.com/v1"


def new_event():
    return {
        "request_id": f"DEMO-{uuid4().hex}",
        "submitted_at": datetime.now(UTC).isoformat(),
        "source_system": "API demo",
        "update_text": "The API trigger reached the Workspace Agent and asked it to write this update.",
        "output_destination": OUTPUT_DESTINATION,
    }


def build_agent_input(event: dict) -> str:
    return textwrap.dedent(f"""
    Request ID: {event["request_id"]}
    Source system: {event["source_system"]}
    Submitted at: {event["submitted_at"]}
    Output destination: {event["output_destination"]}
    Update text: {event["update_text"]}

    Please write this update to the configured destination.
    Start with exactly: Workspace Agent API demo received: {event["request_id"]}
    """).strip()


def trigger_workspace_agent(
    trigger_id: str, access_token: str, payload: dict, idempotency_key: str
) -> dict:
    if not re.fullmatch(r"agtch_[A-Za-z0-9_-]+", trigger_id) or access_token.startswith(
        "sk-"
    ):
        raise ValueError(
            "Use a ChatGPT API trigger ID and a Workspace Agent access token."
        )
    url = f"{API_BASE}/workspace_agents/{trigger_id}/trigger"
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        },
    )

    # Do not forward the bearer token if a proxy or server redirects the POST.
    request.add_unredirected_header("Authorization", f"Bearer {access_token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status != 202:
                return {
                    "ok": False,
                    "status": response.status,
                    "error": {"message": "Expected HTTP 202 Accepted."},
                }
            # Once we have a 202, a lost response body does not undo acceptance.
            result = {"ok": True, "status": 202, "error": None}
            try:
                accepted = json.loads(response.read())
            except (ValueError, OSError, HTTPException, RecursionError):
                return result
            url = (
                accepted.get("conversation_url") if isinstance(accepted, dict) else None
            )
            if (
                isinstance(url, str)
                and url.startswith("https://chatgpt.com/")
                and url.isprintable()
                and access_token not in url
            ):
                result["conversation_url"] = url
            return result
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                body = json.loads(exc.read().decode("utf-8", errors="replace"))
            except (ValueError, OSError, HTTPException, RecursionError):
                body = None
        error = body.get("error") if isinstance(body, dict) else None
        parsed_error = {"message": "No error message returned."}
        if isinstance(error, dict):
            for key in ("message", "code"):
                value = error.get(key)
                if isinstance(value, str) and value.strip():
                    parsed_error[key] = value.replace(access_token, "[redacted]")
        return {"ok": False, "status": exc.code, "error": parsed_error}
    except (OSError, HTTPException):
        # A timeout can happen after the server accepts the event.
        return {
            "ok": False,
            "status": None,
            "error": {
                "message": "Delivery is unknown. Retry with the same idempotency key."
            },
        }


def print_trigger_error(result: dict) -> None:
    status = result.get("status")
    error = result.get("error") or {}
    message = error.get("message", "Unknown error")
    code = error.get("code")

    if status is None:
        print(message)
        return
    print(f"Workspace Agent trigger failed: HTTP {status}")
    print("Message:", message)
    if code:
        print("Code:", code)

    if status == 401:
        print()
        print(
            "Fix: create a fresh ChatGPT Workspace Agent access token from Admin > Access tokens with the Workspace Agents scope."
        )
        print(
            "Do not use an OpenAI Platform API key from platform.openai.com for this endpoint."
        )
    elif status == 403:
        print()
        print(
            "Fix: the token is valid, but the token owner cannot trigger this agent. Share the agent with that user or use a token from an allowed owner."
        )
    elif status == 404:
        print()
        print(
            "Fix: confirm the API channel trigger ID starts with agtch_ and belongs to an agent visible to the token owner."
        )
    elif status == 409:
        print()
        if code == "insufficient_workspace_credits":
            print(
                "Ask a workspace admin to check the credit balance and spending settings."
            )
        else:
            print(
                "Confirm the agent is published and the API channel is active and runnable."
            )


def build_backend_trigger_request(event: dict) -> dict:
    """Create the Workspace Agent trigger request from a source-system event."""
    request_id = event["request_id"]
    if not isinstance(request_id, str) or not re.fullmatch(
        r"[a-zA-Z0-9_-]{1,100}", request_id
    ):
        raise ValueError("Use a short, stable request ID.")
    return {
        "trigger_id": TRIGGER_ID,
        "payload": {
            "conversation_key": f"workspace-agent-api-demo-{request_id}",
            "input": build_agent_input(event),
        },
        "idempotency_key": f"workspace-agent-api-demo-{request_id}-v1",
    }


def handle_source_event(event: dict, *, live: bool = False) -> dict:
    """Preview or send the backend trigger call."""
    trigger_request = build_backend_trigger_request(event)
    result = {
        "request_id": event["request_id"],
        "conversation_key": trigger_request["payload"]["conversation_key"],
        "idempotency_key": trigger_request["idempotency_key"],
        "queued": False,
        "status": None,
    }

    if live:
        if not TRIGGER_ID or not ACCESS_TOKEN:
            raise RuntimeError(
                "Set WORKSPACE_AGENT_TRIGGER_ID and WORKSPACE_AGENT_ACCESS_TOKEN before live=True."
            )
        trigger_result = trigger_workspace_agent(
            trigger_request["trigger_id"],
            ACCESS_TOKEN,
            trigger_request["payload"],
            trigger_request["idempotency_key"],
        )
        result["status"] = trigger_result["status"]
        if result["status"] == 202:
            result["queued"] = True
        elif result["status"] in {401, 403, 404, 409}:
            result["queued"] = False
        else:
            result["queued"] = None
        if trigger_result.get("conversation_url"):
            result["conversation_url"] = trigger_result["conversation_url"]
        if not trigger_result["ok"]:
            result["error"] = trigger_result["error"]

    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Trigger a real workspace agent. Its tools may write to the configured destination.",
    )
    parser.add_argument(
        "--event", type=Path, help="Reuse a trusted event saved by --save."
    )
    parser.add_argument(
        "--save",
        type=Path,
        help="Save a new event before delivery for reliable retries.",
    )
    args = parser.parse_args()
    if args.event and args.save:
        parser.error("Use --save for a new event or --event to replay it.")
    if args.live and not (args.save or args.event):
        parser.error("Use --save or --event so a retry preserves the request ID.")
    event = (
        json.loads(args.event.read_text(encoding="utf-8"))
        if args.event
        else new_event()
    )
    if args.save:
        with args.save.open("x", encoding="utf-8") as file:
            json.dump(event, file, indent=2)
    print(json.dumps(build_backend_trigger_request(event)["payload"], indent=2))
    result = handle_source_event(event, live=args.live)
    print(json.dumps(result, indent=2))
    if args.live and not result["queued"]:
        print_trigger_error(result)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
