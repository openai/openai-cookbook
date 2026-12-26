"""Migrate a fictional order assistant. Only an explicit --live run uses the API."""

import argparse
import base64
import os
import secrets
import sys
import time
from contextlib import contextmanager

MODEL = "gpt-6.3-astra"
QUESTIONS = (
    "What is the status of order A104? Reply with only the status.",
    "Which order did I ask about? Reply with only the order ID.",
)
ORDER_TOOL = {
    "type": "function",
    "name": "lookup_order",
    "description": "Read the current status of one order by its ID.",
    "parameters": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
        "additionalProperties": False,
    },
}
# In production, scope this query to the authenticated customer on the server.
ORDERS = {"A104": "shipped", "B205": "processing"}


class MigrationError(Exception):
    """A failed check with a safe, local diagnostic."""


def lookup_order(args):
    if not isinstance(args, dict) or set(args) != {"order_id"}:
        raise ValueError("Expected one order ID.")
    order_id = args["order_id"]
    if not isinstance(order_id, str) or order_id not in ORDERS:
        raise ValueError("Order unavailable.")
    return {"order_id": order_id, "status": ORDERS[order_id]}


def check_order(answer, lookups):
    if answer.strip().casefold() != "shipped" or lookups != ["A104"]:
        raise MigrationError("Expected shipped and exactly one lookup for A104.")


def delete_session(sessions, sid):
    from openai import ConflictError

    for attempt in range(4):
        try:
            result = sessions.delete(sid)
        except ConflictError:
            if attempt == 0:
                sessions.events.create(
                    sid, events=[{"type": "agent.session.input.cancel"}]
                )
            time.sleep(0.5)
        else:
            if result.deleted and result.id == sid:
                return
            break
    raise MigrationError("Session deletion was not confirmed.")


@contextmanager
def session(sessions, *, agent, question, environment=None, tool_handlers=None):
    """Save the ID before processing tools so a failed turn can still be cleaned up."""
    sid = None
    try:
        with sessions.create(
            agent=agent,
            environment=environment or {"type": "none"},
            input=question,
            stream=True,
            spend_control={"limit": 100},
            expires_after={"anchor": "last_active_at", "minutes": 15},
            tool_handlers=tool_handlers,
        ).with_result_collection() as stream:
            for event in stream:
                if event.type == "agent.session.created":
                    sid = event.session.id
                    break
                if event.type == "agent.session.turn.created":
                    sid = event.session_id
                    break
            if not sid:
                raise MigrationError(
                    "No session ID received. Check the project before retrying."
                )
            first = stream.get_final_result()
        if first.session_id != sid:
            raise MigrationError("Unexpected session in the first reply.")
        yield first
    finally:
        if sid:
            failed = sys.exc_info()[0] is not None
            try:
                delete_session(sessions, sid)
            except Exception:
                print(f"Check cleanup of session {sid}.", file=sys.stderr)
                if not failed:
                    raise MigrationError("Session cleanup failed.") from None


def run_orders(sessions, model):
    lookups = []

    def lookup(args):
        if lookups:
            raise ValueError("No additional lookup allowed.")
        result = lookup_order(args)
        lookups.append(result["order_id"])
        return result

    agent = {
        "model": model,
        "instructions": (
            "Call lookup_order once for a status. Reply with only the status. "
            "Use history for the follow-up. Never guess a missing order."
        ),
        "tools": [ORDER_TOOL],
    }
    with session(
        sessions,
        agent=agent,
        question=QUESTIONS[0],
        tool_handlers={"lookup_order": lookup},
    ) as first:
        check_order(first.output_text, lookups)
        # Subscribe before submitting the second question in this same idle session.
        with sessions.stream(first.session_id, input=QUESTIONS[1]) as stream:
            second = stream.get_final_result()
        if second.session_id != first.session_id or second.turn_id == first.turn_id:
            raise MigrationError("Expected a new turn in the original session.")
        # A correct answer can hide an extra or failed call. Verify the saved history too.
        calls = [
            item
            for item in sessions.items.list(first.session_id)
            if item.type == "function_call"
        ]
        if (
            len(calls) != 1
            or calls[0].name != "lookup_order"
            or calls[0].turn_id != first.turn_id
            or calls[0].status != "completed"
        ):
            raise MigrationError(
                "Expected one completed lookup on the first turn only."
            )
        if second.output_text.strip() != "A104":
            raise MigrationError("Expected A104 from history without another lookup.")
    return "Turn 1: shipped (one lookup). Turn 2: A104 (no lookup)."


def run_csv(sessions, model):
    # Only the file contains the random reference, so a guess at the status won't pass.
    reference = secrets.token_hex(8)
    csv = f"order_id,status,reference\nA104,shipped,{reference}\n"
    environment = {
        "type": "openai_hosted",
        "network": {"access": "disabled"},
        "files": [
            {
                "type": "inline",
                "path": "/workspace/orders.csv",
                "data": base64.b64encode(csv.encode()).decode(),
            }
        ],
    }
    with session(
        sessions,
        agent={"model": model},
        environment=environment,
        question="Use the shell to read /workspace/orders.csv. For A104 reply with only status,reference (comma, no spaces).",
    ) as result:
        if result.output_text.strip() != f"shipped,{reference}":
            raise MigrationError("Expected the status and reference from the CSV.")
    return "CSV: shipped and matching file reference."


def run_policies(sessions, model):
    status = lookup_order({"order_id": "A104"})["status"]
    question = (
        f"Order status: {status}. Delegate one check to each of two separate subagents. "
        "Shipping: address changes are allowed only before shipment. "
        "Returns: items can be returned within 30 days of delivery. "
        "Wait for both reviews. Can I change the address? When can I return the item? "
        "Answer only in this format: yes/no,number of days,delivery/shipment. "
        "Choose one option per field, use digits for the number and omit spaces."
    )
    agent = {
        "model": model,
        "multi_agent": {"enabled": True, "max_concurrent_subagents": 2},
    }
    with session(sessions, agent=agent, question=question) as result:
        sid = result.session_id
        reviewers = list(sessions.subagents.list(sid))
        if len(reviewers) != 2 or len({r.id for r in reviewers}) != 2:
            raise MigrationError("Expected two distinct reviewers.")
        for reviewer in reviewers:
            latest = sessions.subagents.turns.list(
                reviewer.id, session_id=sid, limit=1, order="desc"
            )
            if not latest.data or latest.data[0].status != "completed":
                raise MigrationError("A reviewer did not finish.")
        if result.output_text.strip().casefold() != "no,30,delivery":
            raise MigrationError("The policy decision changed.")
    return (
        "Two reviewers completed. No address change. Return within 30 days of delivery."
    )


RUNS = {"orders": run_orders, "csv": run_csv, "policies": run_policies}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", choices=RUNS, help="Start one billable OpenAI session."
    )
    args = parser.parse_args(argv)
    if not args.live:
        record = lookup_order({"order_id": "A104"})
        check_order(record["status"], [record["order_id"]])
        print("Local fixture: A104 is shipped. No model ran.")
        return 0

    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        parser.error("Set OPENAI_API_KEY for a live run.")
    try:
        from openai import OpenAI

        model = os.environ.get("OPENAI_MODEL", "").strip() or MODEL
        with OpenAI(
            api_key=key, base_url="https://api.openai.com/v1", timeout=90, max_retries=0
        ) as client:
            print(RUNS[args.live](client.beta.agents.sessions, model))
    except MigrationError as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            f"{type(exc).__name__}: check SDK installation, access and session state before retrying.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
