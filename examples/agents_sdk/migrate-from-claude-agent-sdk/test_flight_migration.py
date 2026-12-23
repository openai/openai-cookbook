"""Run the actual SDK loop with scripted Responses items and no network."""

import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

from agents import Model, ModelResponse, Usage
from agents.exceptions import MaxTurnsExceeded
from agents.tracing.provider import DefaultTraceProvider
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

import flight_migration as demo


def setUpModule():
    # Avoid initializing the SDK's default network exporter in offline tests.
    provider = patch(
        "agents.tracing.setup.GLOBAL_TRACE_PROVIDER", DefaultTraceProvider()
    )
    provider.start()
    unittest.addModuleCleanup(provider.stop)


def tool(name, arguments="{}", seq=1):
    return ResponseFunctionToolCall(
        name=name, arguments=arguments, call_id=f"call_{seq}", type="function_call"
    )


def bag(booking="AS-301", count=1):
    return tool("add_checked_bag", json.dumps({"booking_id": booking, "bags": count}))


def answer(flight_id):
    return ResponseOutputMessage(
        id="msg_result",
        role="assistant",
        status="completed",
        type="message",
        content=[
            ResponseOutputText(
                type="output_text",
                annotations=[],
                text=json.dumps({"flight_id": flight_id}),
            )
        ],
    )


def journey(result):
    return Script(
        [tool("search_flights")],
        [tool("check_travel_policy", seq=2)],
        [answer(result)],
    )


class Script(Model):
    def __init__(self, *steps):
        self.steps = list(steps)
        self.seen = []

    async def get_response(self, *args, **kwargs):
        self.seen.append(kwargs)
        if not self.steps:
            raise AssertionError("Unexpected additional model call")
        return ModelResponse(output=self.steps.pop(0), usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise AssertionError("No streaming expected")


class PolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_refundable_and_inclusive_budget(self):
        self.assertEqual(demo.eligible(641), [])
        self.assertEqual(demo.eligible(642), ["AS-301"])
        self.assertEqual(demo.eligible(734), ["AS-301"])
        self.assertEqual(demo.eligible(735), ["AS-301", "UA-882"])

    async def test_recommend_and_escalate(self):
        for limit, expected in [(700, "AS-301"), (600, None)]:
            model = journey(expected)
            self.assertEqual(await demo.recommend(model, limit), expected)
            self.assertFalse(model.steps)
            for step in model.seen:
                self.assertEqual(
                    [t.name for t in step["tools"]],
                    ["search_flights", "check_travel_policy"],
                )
                self.assertIs(step["model_settings"].store, False)
                self.assertIs(step["model_settings"].parallel_tool_calls, False)
            outputs = [
                i["output"]
                for i in model.seen[-1]["input"]
                if i.get("type") == "function_call_output"
            ]
            self.assertEqual(len(outputs), 2)
            self.assertIn("DL-441", str(outputs[0]))
            self.assertEqual("AS-301" in str(outputs[1]), limit == 700)

    async def test_guessing_the_right_answer_is_insufficient(self):
        with self.assertRaisesRegex(ValueError, "search"):
            await demo.recommend(Script([answer("AS-301")]), 700)

    async def test_check_before_search_fails(self):
        model = Script(
            [tool("check_travel_policy")],
            [tool("search_flights", seq=2)],
            [answer("AS-301")],
        )
        with self.assertRaisesRegex(ValueError, "search"):
            await demo.recommend(model, 700)

    async def test_block_bad_recommendations(self):
        for limit, value in [
            (700, "DL-441"),
            (700, "UA-882"),
            (700, None),
            (600, "AS-301"),
        ]:
            with self.assertRaisesRegex(ValueError, "fixture"):
                await demo.recommend(journey(value), limit)

    async def test_repeated_tools_stop(self):
        with self.assertRaises(MaxTurnsExceeded):
            await demo.recommend(
                Script(*[[tool("search_flights", seq=i)] for i in range(3)]), 700
            )


class ApprovalTests(unittest.IsolatedAsyncioTestCase):
    async def test_approve_once(self):
        booking = demo.Booking()
        model = Script([bag()])

        def decide(prompt):
            self.assertIn("AS-301", prompt)
            self.assertIn("one bag", prompt)
            self.assertEqual(booking.bags, 0)
            return "y"

        with patch("builtins.input", side_effect=decide) as ask:
            await demo.baggage(model, booking)
            ask.assert_called_once()
        self.assertEqual(booking.bags, 1)
        self.assertEqual(len(model.seen), 1)
        self.assertEqual([t.name for t in model.seen[0]["tools"]], ["add_checked_bag"])
        with self.assertRaisesRegex(ValueError, "fresh"):
            await demo.baggage(model, booking)

    async def test_reject_preserves_booking(self):
        for decision in ["", "n", "yes", EOFError()]:
            booking = demo.Booking()
            model = Script([bag()])
            with patch("builtins.input", side_effect=[decision]) as ask:
                await demo.baggage(model, booking)
                ask.assert_called_once()
            self.assertEqual(booking.bags, 0)
            self.assertEqual(len(model.seen), 1)

    async def test_unexpected_arguments_never_prompt(self):
        for call in [
            bag("other"),
            bag(count=2),
            tool("add_checked_bag", '{"booking_id":"AS-301","bags":2,"bags":1}'),
            bag(count=True),
            bag(count=1.0),
            bag(count="1"),
            tool("add_checked_bag", '{"booking_id":"AS-301","bags":1,"price":100}'),
        ]:
            booking = demo.Booking()
            with patch("builtins.input") as ask, self.assertRaises(ValueError):
                await demo.baggage(Script([call]), booking)
            ask.assert_not_called()
            self.assertEqual(booking.bags, 0)

    async def test_fail_closed_on_extra_calls(self):
        other = bag()
        other.call_id = "call_2"
        booking = demo.Booking()
        with (
            patch("builtins.input") as ask,
            self.assertRaisesRegex(ValueError, "paused"),
        ):
            await demo.baggage(Script([bag(), other]), booking)
        ask.assert_not_called()
        self.assertEqual(booking.bags, 0)


class CommandTests(unittest.TestCase):
    def test_offline_is_default_even_with_a_key(self):
        output = io.StringIO()
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}),
            patch("sys.argv", ["flight_migration.py"]),
            patch("flight_migration.AsyncOpenAI") as client,
            contextlib.redirect_stdout(output),
        ):
            demo.main()
        self.assertEqual(
            output.getvalue().splitlines(), ["$700: AS-301", "$600: escalate"]
        )
        client.assert_not_called()

    def test_avoid_accidental_paid_calls(self):
        for args in [["--bag"], ["--live"], ["--l"]]:
            with (
                patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
                patch("sys.argv", ["flight_migration.py", *args]),
                patch("flight_migration.AsyncOpenAI") as client,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                demo.main()
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
