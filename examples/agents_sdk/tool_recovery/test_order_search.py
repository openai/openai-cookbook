"""Offline tests for the recovery policy and the real Agents SDK loop."""

import asyncio
import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import AsyncMock, call, patch

from agents import ModelResponse, Usage
from agents.tracing.provider import DefaultTraceProvider
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)
from pydantic import ValidationError

import order_search as app

ACCOUNT = "ACCOUNT-001"
QUERY = app.Search(account_id=ACCOUNT, status="delayed")
ROW = dict(
    account_id=ACCOUNT, order_id="ORDER-1001", status="delayed", carrier="Ground"
)
FOUND = app.Result("found", ("ORDER-1001",))
HANDOFF = app.Result("handoff")
GROUND = call(ACCOUNT, "delayed", "Ground")
AIR = call(ACCOUNT, "delayed", "Air")
ANY = call(ACCOUNT, "delayed", None)


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_then_empty_removes_only_the_guess(self):
        lookup = AsyncMock(side_effect=[TimeoutError, [], [ROW]])
        query = app.Search(account_id=ACCOUNT, status="delayed", inferred_carrier="Air")
        self.assertEqual(await app.search_orders(query, lookup), FOUND)
        self.assertEqual(lookup.await_args_list, [AIR, AIR, ANY])
        self.assertEqual(query.inferred_carrier, "Air")

    async def test_requested_carrier_always_wins(self):
        for guess in ("Air", "Ground", None):
            with self.subTest(guess=guess):
                query = app.Search(
                    account_id=ACCOUNT,
                    status="delayed",
                    requested_carrier="Ground",
                    inferred_carrier=guess,
                )
                lookup = AsyncMock(side_effect=[TimeoutError, []])
                self.assertEqual(
                    await app.search_orders(query, lookup), app.Result("no_match")
                )
                self.assertEqual(lookup.await_args_list, [GROUND, GROUND])

    async def test_empty_without_guess_is_final(self):
        lookup = AsyncMock(return_value=[])
        self.assertEqual(await app.search_orders(QUERY, lookup), app.Result("no_match"))
        self.assertEqual(lookup.await_args_list, [ANY])

    async def test_retries_share_one_budget(self):
        query = app.Search(account_id=ACCOUNT, status="delayed", inferred_carrier="Air")
        for responses, expected in [
            ([TimeoutError, TimeoutError, TimeoutError], [AIR, AIR, AIR]),
            ([TimeoutError, TimeoutError, []], [AIR, AIR, AIR]),
            ([[], TimeoutError, TimeoutError], [AIR, ANY, ANY]),
        ]:
            with self.subTest(responses=responses):
                lookup = AsyncMock(side_effect=responses)
                self.assertEqual(await app.search_orders(query, lookup), HANDOFF)
                self.assertEqual(lookup.await_args_list, expected)

    async def test_reject_entire_untrusted_batch(self):
        wrong = [
            {"account_id": "ACCOUNT-002"},
            {"status": "shipped"},
            {"order_id": "ACCOUNT-002"},
            {"order_id": "ORDER-1001\n"},
            {"order_id": "  "},
            {"order_id": {"private": "value"}},
            {"carrier": None},
        ]
        for raw in (
            None,
            {},
            [None],
            [dict(ROW, private="hidden")],
            *([ROW, ROW | w] for w in wrong),
        ):
            with self.subTest(raw=raw):
                lookup = AsyncMock(return_value=raw)
                self.assertEqual(await app.search_orders(QUERY, lookup), HANDOFF)
                lookup.assert_awaited_once()

    async def test_wrong_carrier_is_not_an_empty_result(self):
        query = app.Search(account_id=ACCOUNT, status="delayed", inferred_carrier="Air")
        lookup = AsyncMock(return_value=[ROW])
        self.assertEqual(await app.search_orders(query, lookup), HANDOFF)
        self.assertEqual(lookup.await_args_list, [AIR])

    async def test_permission_and_backend_errors_stop_immediately(self):
        for error in (PermissionError, RuntimeError):
            lookup = AsyncMock(side_effect=error("sensitive backend detail"))
            self.assertEqual(await app.search_orders(QUERY, lookup), HANDOFF)
            lookup.assert_awaited_once()

    async def test_real_deadline_and_cancellation(self):
        async def slow(*args):
            await asyncio.sleep(60)

        with patch.object(app, "TIMEOUT_SECONDS", 0.005):
            lookup = AsyncMock(side_effect=slow)
            self.assertEqual(await app.search_orders(QUERY, lookup), HANDOFF)
            self.assertEqual(lookup.await_count, 3)
        with self.assertRaises(asyncio.CancelledError):
            await app.search_orders(
                QUERY, AsyncMock(side_effect=asyncio.CancelledError)
            )

    async def test_late_reply_is_not_trusted(self):
        async def late(*args):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                return [ROW]

        with patch.object(app, "TIMEOUT_SECONDS", 0.005):
            self.assertEqual(await app.search_orders(QUERY, late), HANDOFF)

    async def test_account_cannot_change_during_backoff(self):
        query = app.Search(account_id=ACCOUNT, status="delayed")

        async def switch_account(delay):
            with self.assertRaises(ValidationError):
                query.account_id = "ACCOUNT-002"  # ty: ignore[invalid-assignment]

        lookup = AsyncMock(side_effect=[TimeoutError, [ROW]])
        with patch("asyncio.sleep", switch_account):
            self.assertEqual(await app.search_orders(query, lookup), FOUND)
        self.assertEqual(lookup.await_args_list, [ANY, ANY])


def tool(arguments='{"status":"delayed"}', call_id="call_1"):
    return ResponseFunctionToolCall(
        name="find_orders", arguments=arguments, type="function_call", call_id=call_id
    )


def model_with(*items):
    model = app.ScriptedModel()
    model.get_response = AsyncMock(
        return_value=ModelResponse(output=list(items), usage=Usage(), response_id=None)
    )
    return model


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(
            patch("socket.socket.connect", side_effect=AssertionError("network"))
        )
        self.enterContext(
            patch("agents.tracing.setup.GLOBAL_TRACE_PROVIDER", DefaultTraceProvider())
        )

    async def test_only_status_reaches_the_model(self):
        model = app.ScriptedModel()
        lookup = AsyncMock(side_effect=[TimeoutError, [ROW]])
        with patch.object(model, "get_response", wraps=model.get_response) as respond:
            self.assertEqual(await app.check_orders(QUERY, lookup, model), FOUND)
            respond.assert_awaited_once()
            assert respond.await_args is not None
            args = respond.await_args.kwargs
        self.assertNotIn(ACCOUNT, repr(args["input"]))
        schema = args["tools"][0].params_json_schema
        self.assertEqual(list(schema["properties"]), ["status"])
        self.assertFalse(schema["additionalProperties"])
        self.assertIs(args["model_settings"].store, False)
        self.assertIs(args["model_settings"].parallel_tool_calls, False)
        self.assertEqual(args["model_settings"].tool_choice, "required")
        self.assertEqual(lookup.await_args_list, [ANY, ANY])

    async def test_fabricated_answer_is_not_a_tool_result(self):
        message = ResponseOutputMessage(
            id="message",
            role="assistant",
            status="completed",
            type="message",
            content=[
                ResponseOutputText(
                    type="output_text",
                    annotations=[],
                    text='{"outcome":"found","order_ids":["ORDER-1001"]}',
                )
            ],
        )
        lookup = AsyncMock()
        self.assertEqual(
            await app.check_orders(QUERY, lookup, model_with(message)), HANDOFF
        )
        lookup.assert_not_awaited()

    async def test_mismatched_or_invalid_arguments(self):
        for args in ('{"status":"shipped"}', "{}", "bad json", '{"status":null}'):
            with self.subTest(args=args):
                lookup = AsyncMock()
                self.assertEqual(
                    await app.check_orders(QUERY, lookup, model_with(tool(args))),
                    HANDOFF,
                )
                lookup.assert_not_awaited()

    async def test_extra_arguments_cannot_change_scope(self):
        model = model_with(
            tool('{"status":"delayed","account_id":"ACCOUNT-002","carrier":"Air"}')
        )
        lookup = AsyncMock(return_value=[ROW])
        result = await app.check_orders(QUERY, lookup, model)
        # A strict SDK may reject the call before invoking the function.
        if lookup.await_count:
            self.assertEqual(lookup.await_args_list, [ANY])
            self.assertEqual(result, FOUND)
        else:
            self.assertEqual(result, HANDOFF)

    async def test_duplicate_calls_cannot_reset_the_budget(self):
        lookup = AsyncMock(side_effect=TimeoutError)
        model = model_with(tool(), tool(call_id="call_2"))
        self.assertEqual(await app.check_orders(QUERY, lookup, model), HANDOFF)
        self.assertLessEqual(lookup.await_count, 3)

    async def test_independent_concurrent_requests(self):
        async def lookup(account, status, carrier):
            await asyncio.sleep(0)
            order_id = "ORDER-1001" if account == ACCOUNT else "ORDER-2002"
            return [dict(ROW, account_id=account, order_id=order_id)]

        other = app.Search(account_id="ACCOUNT-002", status="delayed")
        results = await asyncio.gather(
            *(app.check_orders(q, lookup, app.ScriptedModel()) for q in (QUERY, other))
        )
        self.assertEqual(results, [FOUND, app.Result("found", ("ORDER-2002",))])

    async def test_offline_even_with_a_key(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="unused"),
            patch("sys.argv", ["order_search.py"]),
            patch.object(app, "AsyncOpenAI") as client,
            redirect_stdout(io.StringIO()) as output,
        ):
            await app.main()
            client.assert_not_called()
        self.assertEqual(
            output.getvalue().splitlines(),
            [
                "Air timed out -> Air empty -> any carrier matched => found ORDER-1001",
                "Air timed out -> Air empty => no_match",
                "Air timed out -> Air timed out -> Air empty => handoff",
            ],
        )

    async def test_live_runs_just_the_first_case(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="fake"),
            patch("sys.argv", ["order_search.py", "--live"]),
            patch.object(app, "AsyncOpenAI") as client,
            patch.object(
                app, "OpenAIResponsesModel", return_value=app.ScriptedModel()
            ) as model,
            redirect_stdout(io.StringIO()) as output,
        ):
            await app.main()
        client.assert_called_once_with(timeout=30, max_retries=0)
        model.assert_called_once_with(
            app.MODEL, client.return_value.__aenter__.return_value
        )
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertIn("found ORDER-1001", output.getvalue())

    async def test_live_requires_an_explicit_key(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY=" "),
            patch("sys.argv", ["order_search.py", "--live"]),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as stopped,
        ):
            await app.main()
        self.assertEqual(stopped.exception.code, 2)
