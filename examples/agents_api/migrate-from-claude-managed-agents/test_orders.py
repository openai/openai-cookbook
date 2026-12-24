"""Exercise the real SDK against fictional event streams without a network."""

import base64
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import httpx2
from openai import OpenAI, OpenAIError

import orders

SESSION = {"id": "sess_example", "object": "agent.session"}
CREATED = {"type": "agent.session.created", "session": SESSION}
IDLE = {"type": "agent.session.idle", "session": {**SESSION, "status": "idle"}}
DELETED = {"id": SESSION["id"], "object": "agent.session.deleted", "deleted": True}
PATH = "/v1/agents/sessions"
EVENTS = PATH + "/sess_example/events"


def turn(turn_id, text, *calls, status="completed"):
    common = {"session_id": SESSION["id"], "turn_id": turn_id}
    details = {"id": turn_id, "session_id": SESSION["id"], "subagent_id": None}
    yield {
        **common,
        "type": "agent.session.turn.created",
        "turn": {**details, "status": "in_progress"},
    }
    for call_id, arguments in calls:
        yield {
            **common,
            "type": "agent.session.turn.item.added",
            "item": {
                "type": "function_call",
                "id": f"item_{call_id}",
                "name": "lookup_order",
                "turn_id": turn_id,
                "call_id": call_id,
                "arguments": arguments,
                "status": "in_progress",
            },
        }
    yield {
        **common,
        "type": "agent.session.turn.item.done",
        "output_index": len(calls),
        "item": {
            "id": "message_1",
            "type": "message",
            "role": "assistant",
            "phase": "final_answer",
            "turn_id": turn_id,
            "status": "completed",
            "content": [{"type": "output_text", "text": text}],
        },
    }
    yield {
        **common,
        "type": f"agent.session.turn.{status}",
        "turn": {**details, "status": status},
    }
    yield IDLE


def events(*frames):
    wire = "".join(
        "data: " + json.dumps({**event, "event_id": f"ev_{i}"}) + "\n\n"
        for i, event in enumerate(frames)
    )
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        stream=httpx2.ByteStream(wire.encode()),
    )


def ok(data=None):
    return httpx2.Response(200, json={} if data is None else data)


LOOKUP = ("call_1", {"order_id": "A104"})


SAVED = {
    "id": "item_1",
    "turn_id": "turn_1",
    "call_id": "call_1",
    "type": "function_call",
    "arguments": {"order_id": "A104"},
    "name": "lookup_order",
    "status": "completed",
}


def page(*items):
    return ok({"object": "list", "data": list(items), "has_more": False})


class MigrationTests(unittest.TestCase):
    def replay(self, run, *responses):
        pending = iter(responses)
        self.requests = []

        def send(request):
            self.requests.append(
                (request.method, request.url.path, json.loads(request.content or b"{}"))
            )
            return next(pending)

        with OpenAI(
            api_key="offline",
            base_url="https://example.invalid/v1",
            max_retries=0,
            http_client=httpx2.Client(transport=httpx2.MockTransport(send)),
        ) as client:
            return run(client.beta.agents.sessions, orders.MODEL)

    def test_duplicate_tool_notification_and_follow_up(self):
        result = self.replay(
            orders.run_orders,
            events(CREATED, *turn("turn_1", "shipped", LOOKUP, LOOKUP)),
            ok(),
            ok(IDLE["session"]),
            events(IDLE, *turn("turn_2", "A104")),
            ok(),
            page(SAVED),
            ok(DELETED),
        )
        self.assertIn("no lookup", result)
        self.assertEqual(
            [(m, p) for m, p, _ in self.requests],
            [
                ("POST", PATH),
                ("POST", EVENTS),
                ("GET", PATH + "/sess_example"),
                ("GET", EVENTS),
                ("POST", EVENTS),
                ("GET", PATH + "/sess_example/items"),
                ("DELETE", PATH + "/sess_example"),
            ],
        )
        setup, tool, _, _, follow_up, _, _ = [r[2] for r in self.requests]
        self.assertEqual(setup["environment"], {"type": "none"})
        self.assertEqual(setup["input"], orders.QUESTIONS[0])
        self.assertEqual(setup["agent"]["tools"], [orders.ORDER_TOOL])
        self.assertEqual(setup["spend_control"], {"limit": 100})
        self.assertEqual(setup["expires_after"]["minutes"], 15)
        (sent,) = tool["events"]
        self.assertEqual((sent["turn_id"], sent["call_id"]), ("turn_1", "call_1"))
        self.assertTrue(sent["success"])
        self.assertEqual(
            json.loads(sent["output"]), {"order_id": "A104", "status": "shipped"}
        )
        self.assertIn(orders.QUESTIONS[1], json.dumps(follow_up))

    def test_rejects_unknown_orders_and_untrusted_fields(self):
        for args in (
            None,
            [],
            {},
            {"order_id": []},
            {"order_id": "C306"},
            {"order_id": "A104", "customer": "another"},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                orders.lookup_order(args)

    def test_unavailable_order_does_not_disclose_data_or_start_follow_up(self):
        unknown = ("call_2", {"order_id": "C306"})
        with self.assertRaises(orders.MigrationError):
            self.replay(
                orders.run_orders,
                events(CREATED, *turn("turn_1", "shipped", unknown)),
                ok(),
                ok(DELETED),
            )
        (result,) = self.requests[1][2]["events"]
        self.assertFalse(result["success"])
        self.assertNotIn("output", result)
        self.assertNotIn("C306", json.dumps(result))
        self.assertEqual([m for m, _, _ in self.requests], ["POST", "POST", "DELETE"])

    def test_guess_without_lookup_fails(self):
        with self.assertRaises(orders.MigrationError):
            self.replay(
                orders.run_orders,
                events(CREATED, *turn("turn_1", "shipped")),
                ok(DELETED),
            )

    def test_extra_saved_call_fails_even_when_both_answers_match(self):
        with self.assertRaisesRegex(orders.MigrationError, "one completed"):
            self.replay(
                orders.run_orders,
                events(CREATED, *turn("turn_1", "shipped", LOOKUP)),
                ok(),
                ok(IDLE["session"]),
                events(*turn("turn_2", "A104")),
                ok(),
                page(
                    SAVED,
                    {
                        **SAVED,
                        "call_id": "call_2",
                        "turn_id": "turn_2",
                        "status": "failed",
                    },
                ),
                ok(DELETED),
            )

    def test_wrong_answer_or_reused_turn_fails(self):
        for tid, text in (("turn_2", "B205"), ("turn_1", "A104")):
            with self.subTest(tid=tid), self.assertRaises(orders.MigrationError):
                self.replay(
                    orders.run_orders,
                    events(CREATED, *turn("turn_1", "shipped", LOOKUP)),
                    ok(),
                    ok(IDLE["session"]),
                    events(*turn(tid, text)),
                    ok(),
                    *([page(SAVED)] if tid == "turn_2" else []),
                    ok(DELETED),
                )
            self.assertEqual(self.requests[-1][0], "DELETE")

    def test_text_before_failure_cancellation_or_disconnect_never_passes(self):
        for state in ("failed", "cancelled", "disconnect"):
            frames = list(turn("turn_1", "shipped", LOOKUP, status=state))
            if state == "disconnect":
                frames = frames[:-2]
            with self.subTest(state=state), self.assertRaises(OpenAIError):
                self.replay(
                    orders.run_orders, events(CREATED, *frames), ok(), ok(DELETED)
                )
            self.assertEqual(
                [m for m, _, _ in self.requests], ["POST", "POST", "DELETE"]
            )

    @patch("orders.time.sleep")
    def test_active_session_is_cancelled_before_retrying_delete(self, _sleep):
        with self.assertRaisesRegex(orders.MigrationError, "exactly one"):
            self.replay(
                orders.run_orders,
                events(CREATED, *turn("turn_1", "shipped")),
                httpx2.Response(409, json={}),
                ok(),
                ok(DELETED),
            )
        self.assertEqual(
            [m for m, _, _ in self.requests], ["POST", "DELETE", "POST", "DELETE"]
        )
        self.assertEqual(
            self.requests[2][2]["events"], [{"type": "agent.session.input.cancel"}]
        )

    def test_cleanup_failure_preserves_diagnostic(self):
        err = io.StringIO()
        with (
            redirect_stderr(err),
            self.assertRaisesRegex(orders.MigrationError, "exactly one"),
        ):
            self.replay(
                orders.run_orders,
                events(CREATED, *turn("turn_1", "processing")),
                httpx2.Response(500, json={}),
            )
        self.assertIn("sess_example", err.getvalue())

    @patch("orders.secrets.token_hex", return_value="file-check")
    def test_csv_output_must_include_the_file_reference(self, _reference):
        reply = events(CREATED, *turn("turn_1", "shipped,file-check"))
        self.assertIn("matching", self.replay(orders.run_csv, reply, ok(DELETED)))
        setup = self.requests[0][2]
        self.assertNotIn("file-check", setup["input"])
        environment = setup["environment"]
        self.assertEqual(environment["network"], {"access": "disabled"})
        self.assertIn(
            b"A104,shipped,file-check",
            base64.b64decode(environment["files"][0]["data"]),
        )
        with self.assertRaises(orders.MigrationError):
            self.replay(
                orders.run_csv, events(CREATED, *turn("turn_1", "shipped")), ok(DELETED)
            )
        with (
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(orders.MigrationError, "cleanup"),
        ):
            self.replay(
                orders.run_csv,
                events(CREATED, *turn("turn_1", "shipped,file-check")),
                ok({**DELETED, "deleted": False}),
            )

    def test_reviewers_must_be_distinct_and_complete(self):
        def review(first_id, second_id, status, answer="no,30,delivery"):
            reviewers = page({"id": first_id}, {"id": second_id})
            turns = (
                [page({"status": "completed"}), page({"status": status})]
                if first_id != second_id
                else []
            )
            return self.replay(
                orders.run_policies,
                events(CREATED, *turn("turn_1", answer)),
                reviewers,
                *turns,
                ok(DELETED),
            )

        self.assertIn("Two reviewers", review("ship", "return", "completed"))
        self.assertNotIn("A104", self.requests[0][2]["input"])
        for args in (
            ("ship", "ship", "completed"),
            ("ship", "return", "failed"),
            ("ship", "return", "completed", "yes,30,delivery"),
        ):
            with self.subTest(args=args), self.assertRaises(orders.MigrationError):
                review(*args)
            self.assertEqual(self.requests[-1][0], "DELETE")

    @patch("openai.OpenAI")
    def test_paid_work_requires_explicit_command_and_credentials(self, client):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "  "}),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(orders.main([]), 0)
            for args in (
                ["--li", "orders"],
                ["--live", "orders"],
                ["--live", "unknown"],
            ):
                with self.assertRaises(SystemExit) as error:
                    orders.main(args)
                self.assertEqual(error.exception.code, 2)
        client.assert_not_called()

    @patch("openai.OpenAI", side_effect=RuntimeError("private error details"))
    def test_service_errors_are_sanitized(self, _client):
        err = io.StringIO()
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "offline"}),
            redirect_stderr(err),
        ):
            self.assertEqual(orders.main(["--live", "orders"]), 1)
        self.assertNotIn("private error details", err.getvalue())
