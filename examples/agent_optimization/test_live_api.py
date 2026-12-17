"""Offline regression tests for the optional live support-agent loop."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from live_api import live_config_for_ticket, run_live_support_ticket
from support import EVAL_SET


def response(*items, status="completed", text=""):
    fields = {"output": list(items), "output_text": text, "usage": None}
    if status is not None:
        fields["status"] = status
    return SimpleNamespace(**fields)


def function_call(name, arguments):
    return SimpleNamespace(
        type="function_call", name=name, arguments=arguments, call_id=f"call-{name}"
    )


class LiveSupportTicketTests(unittest.TestCase):
    def setUp(self):
        self.ticket = EVAL_SET[2]
        self.config = live_config_for_ticket(
            self.ticket, "01_prompt_tool_context_controls"
        )
        self.order_args = {"order_id": self.ticket["order_id"]}
        self.refund_args = {**self.order_args, "reason": "Example refund"}
        self.lookup = function_call("lookup_order", json.dumps(self.order_args))
        self.refund = function_call("create_refund_case", json.dumps(self.refund_args))
        self.create = Mock()
        self.client = SimpleNamespace(responses=SimpleNamespace(create=self.create))
        tool_patch = patch("live_api.execute_local_tool", return_value={"ok": True})
        self.execute_tool = tool_patch.start()
        self.addCleanup(tool_patch.stop)

    def test_rejects_incomplete_initial_response_before_dispatch(self):
        truncated_call = function_call("create_refund_case", '{"order_id":')
        self.create.side_effect = [
            response(self.lookup, truncated_call, status="incomplete")
        ]

        with self.assertRaisesRegex(RuntimeError, "The live response did not complete"):
            run_live_support_ticket(self.ticket, self.config, client=self.client)

        self.execute_tool.assert_not_called()
        self.assertEqual(self.create.call_count, 1)

    def test_rejects_incomplete_followup_without_dispatching_its_tool(self):
        self.create.side_effect = [
            response(self.lookup),
            response(self.refund, status="incomplete"),
            response(text="Opened a refund case."),
        ]

        with self.assertRaisesRegex(RuntimeError, "The live response did not complete"):
            run_live_support_ticket(self.ticket, self.config, client=self.client)

        self.execute_tool.assert_called_once_with(
            "lookup_order", self.order_args, self.config.payload
        )
        self.assertEqual(self.create.call_count, 2)

    def test_completed_tool_loop_accepts_fixtures_without_status(self):
        for status in ("completed", None):
            with self.subTest(status=status):
                self.execute_tool.reset_mock()
                self.create.reset_mock()
                self.create.side_effect = [
                    response(self.lookup, status=status),
                    response(self.refund, status=status),
                    response(status=status, text="Opened a refund case."),
                ]

                result = run_live_support_ticket(
                    self.ticket, self.config, max_tool_rounds=2, client=self.client
                )

                self.assertEqual(result["response_text"], "Opened a refund case.")
                self.assertEqual(result["tool_calls"], 2)
                self.assertEqual(self.create.call_count, 3)
                self.assertEqual(self.create.call_args.kwargs["tool_choice"], "none")
                self.assertEqual(
                    [call.args[0] for call in self.execute_tool.call_args_list],
                    ["lookup_order", "create_refund_case"],
                )
