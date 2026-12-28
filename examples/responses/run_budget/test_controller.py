"""Exercise the budget controller without making requests."""

import io
import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controller as c  # noqa: E402


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(max_retries=0)
        self.client.responses.input_tokens.count.return_value = SimpleNamespace(
            input_tokens=28
        )
        self.create = self.client.responses.create
        self.reply = SimpleNamespace(
            model=c.STANDARD.model,
            status="completed",
            service_tier="default",
            output_text="Friday",
            usage=SimpleNamespace(
                input_tokens=28,
                output_tokens=21,
                total_tokens=49,
                input_tokens_details=SimpleNamespace(
                    cached_tokens=0, cache_write_tokens=0
                ),
            ),
        )
        self.create.return_value = self.reply
        self.ceiling = Fraction("0.01052")
        self.budget = c.RunBudget(self.ceiling)

    def test_second_generation_blocked(self):
        result = c.demo(self.client)
        self.assertEqual(result["second_request"], "blocked")
        self.assertEqual(result["spent_usd"], "0.001064")
        self.assertEqual(result["budget_usd"], "0.01052")
        self.assertEqual(result["pending_usd"], "0")
        self.client.responses.input_tokens.count.assert_called_once_with(
            **c.request(c.STANDARD)
        )
        self.create.assert_called_once_with(
            **c.request(c.STANDARD),
            max_output_tokens=256,
            service_tier="default",
            store=False,
        )

    def test_article_math_and_offline_default(self):
        with patch.object(c, "OpenAI") as sdk, redirect_stdout(io.StringIO()):
            c.main([])
            sdk.assert_not_called()
        result = c.demo()
        self.assertEqual(result["reservation_usd"], "0.0146")
        self.assertEqual(result["spent_usd"], "0.01")
        self.assertEqual(result["pending_usd"], "0")
        self.assertEqual(result["second_request"], "blocked")

    def test_offline_budget_thresholds(self):
        for limit, drafts, spent, second in [
            ("0.0000001", 0, "0", "skipped"),
            ("0.0145", 0, "0", "skipped"),
            ("0.0145999", 0, "0", "skipped"),
            ("0.0146", 1, "0.01", "blocked"),
            ("0.0245", 1, "0.01", "blocked"),
            ("0.0245999", 1, "0.01", "blocked"),
            ("0.0246", 2, "0.02", "completed"),
            ("0.0246001", 2, "0.02", "completed"),
        ]:
            with (
                self.subTest(limit=limit),
                patch.object(c, "OpenAI") as sdk,
                patch.object(
                    c.OfflineResponses, "create", wraps=c.OfflineResponses().create
                ) as create,
                redirect_stdout(io.StringIO()) as output,
            ):
                c.main(["--budget-usd", limit])
                sdk.assert_not_called()
                self.assertEqual(create.call_count, drafts)
                result = json.loads(output.getvalue())
                self.assertEqual(result["budget_usd"], limit)
                self.assertEqual(result["spent_usd"], spent)
                self.assertEqual(result["pending_usd"], "0")
                self.assertEqual(result["second_request"], second)
                self.assertEqual(result["reply"] is None, drafts == 0)

    def test_offline_budget_rejects_invalid_values_and_live_calls(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="placeholder"),
            patch.object(c, "OpenAI") as sdk,
            redirect_stderr(io.StringIO()),
        ):
            for value in ("0", "-1", "nan", "0.00000001", "1/0"):
                with self.subTest(value=value), self.assertRaises(SystemExit):
                    c.main(["--budget-usd", value])
            with self.assertRaises(SystemExit):
                c.main(["--live", "--confirm-rates", "--budget-usd", "1"])
            sdk.assert_not_called()
        with self.assertRaises(ValueError):
            c.demo(self.client, budget_usd=Fraction(1))
        self.client.responses.input_tokens.count.assert_not_called()
        self.create.assert_not_called()

    def test_opt_in_and_key_required(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(c, "OpenAI") as sdk,
            redirect_stderr(io.StringIO()),
        ):
            for flags in (
                ["--live"],
                ["--confirm-rates"],
                ["--live", "--confirm-rates"],
                ["--l", "--confirm-rates"],
            ):
                with self.assertRaises(SystemExit):
                    c.main(flags)
            sdk.assert_not_called()

    def test_errors_do_not_print_credentials_or_text(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="placeholder"),
            patch.object(c, "OpenAI") as sdk,
            redirect_stderr(io.StringIO()) as error,
            redirect_stdout(io.StringIO()) as output,
        ):
            sdk.return_value.__enter__.return_value = self.client
            self.create.side_effect = TimeoutError("private details")
            with self.assertRaises(SystemExit):
                c.main(["--live", "--confirm-rates"])
            sdk.assert_called_once_with(max_retries=0, timeout=60)
            self.assertNotIn("private", error.getvalue())
            self.assertNotIn("placeholder", error.getvalue())
            self.assertFalse(output.getvalue())
            self.create.assert_called_once()

    def test_count_and_retries_checked_before_generation(self):
        self.client.max_retries = 1
        with self.assertRaises(ValueError):
            c.demo(self.client)
        self.client.responses.input_tokens.count.assert_not_called()
        self.client.max_retries = 0
        for count in [0, -1, True, 101, 1.1]:
            self.client.responses.input_tokens.count.return_value.input_tokens = count
            with self.assertRaises(ValueError):
                c.demo(self.client)
        self.create.assert_not_called()

    def test_invalid_usage_fails_closed(self):
        for field, value in [
            ("total_tokens", 48),
            ("output_tokens", True),
            ("input_tokens", None),
            ("input_tokens_details", None),
        ]:
            with (
                self.subTest(field=field),
                patch.object(self.reply.usage, field, value),
            ):
                self.check_pending()
        details = self.reply.usage.input_tokens_details
        for field, value in [
            ("cached_tokens", 29),
            ("cache_write_tokens", -1),
            ("cache_write_tokens", 1),
        ]:
            with self.subTest(field=field), patch.object(details, field, value):
                self.check_pending()

    def check_pending(self):
        budget = c.RunBudget(self.ceiling)
        with self.assertRaises((c.UncertainCharge, AttributeError)):
            c._send(self.client, 28, budget)
        self.assertTrue(budget.blocked)
        self.assertEqual(budget.pending, self.ceiling)
        self.assertEqual(budget.spent, 0)
        with self.assertRaises(c.UncertainCharge):
            budget.reserve(self.ceiling)

    def test_default_cache_writes_counted_once(self):
        d = self.reply.usage.input_tokens_details
        d.cache_write_tokens = 5
        d.cached_tokens = 12
        d.cache_write_tokens_details = SimpleNamespace(
            ttl_30m_tokens=5, ttl_12h_tokens=0
        )
        self.assertEqual(
            c.actual_cost(self.reply.usage, c.STANDARD), Fraction("0.0009828")
        )
        d.cache_write_tokens_details.ttl_12h_tokens = 5
        self.check_pending()

    def test_unexpected_model_or_tier(self):
        for key in ("model", "service_tier"):
            with patch.object(self.reply, key, "unexpected"):
                self.check_pending()

    def test_timeout_keeps_reservation(self):
        self.create.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            c._send(self.client, 28, self.budget)
        self.assertEqual(self.budget.pending, self.ceiling)
        self.assertTrue(self.budget.blocked)
        with self.assertRaises(c.UncertainCharge):
            c._send(self.client, 28, self.budget)
        self.create.assert_called_once()

    def test_timeout_preserves_other_in_flight_settlement(self):
        self.reply.usage.output_tokens = 20
        self.reply.usage.total_tokens = 48
        for timeout_first in (True, False):
            with self.subTest(timeout_first=timeout_first):
                self.check_overlap(timeout_first)

    def check_overlap(self, timeout_first):
        budget = c.RunBudget(3 * self.ceiling)
        known = Fraction("0.001024")
        started, release = Event(), Event()
        waiting = Mock(max_retries=0)
        immediate = Mock(max_retries=0)

        def delayed_response(**kwargs):
            started.set()
            self.assertTrue(release.wait(timeout=10))
            if not timeout_first:
                raise TimeoutError("simulated timeout")
            return self.reply

        waiting.responses.create.side_effect = delayed_response
        immediate.responses.create.return_value = self.reply
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(c._send, waiting, 28, budget)
            try:
                self.assertTrue(started.wait(timeout=10))
                if timeout_first:
                    immediate.responses.create.side_effect = TimeoutError
                    with self.assertRaises(TimeoutError):
                        c._send(immediate, 28, budget)
                    self.assertTrue(budget.blocked)
                    self.assertEqual(budget.pending, 2 * self.ceiling)
                else:
                    self.assertEqual(c._send(immediate, 28, budget), "Friday")
                    self.assertEqual(budget.spent, known)
                    self.assertEqual(budget.pending, self.ceiling)
            finally:
                release.set()
            if timeout_first:
                self.assertEqual(future.result(timeout=10), "Friday")
            else:
                with self.assertRaisesRegex(TimeoutError, "simulated timeout"):
                    future.result(timeout=10)

        self.assertTrue(budget.blocked)
        self.assertEqual(budget.spent, known)
        self.assertEqual(budget.pending, self.ceiling)
        self.assertLess(budget.spent + budget.pending + self.ceiling, budget.maximum)
        with self.assertRaises(c.UncertainCharge):
            c._send(self.client, 28, budget)
        self.create.assert_not_called()
        waiting.responses.create.assert_called_once()
        immediate.responses.create.assert_called_once()

    def test_incomplete_records_known_cost_and_blocks(self):
        self.reply.status = "incomplete"
        with self.assertRaises(c.UncertainCharge):
            c._send(self.client, 28, self.budget)
        self.assertTrue(self.budget.blocked)
        self.assertEqual(self.budget.pending, 0)
        self.assertEqual(self.budget.spent, Fraction("0.001064"))

    def test_empty_reply_records_known_cost_and_stops(self):
        for text in ("", "  \n", None):
            with self.subTest(text=text):
                self.create.reset_mock()
                self.reply.output_text = text
                budget = c.RunBudget(2 * self.ceiling)
                with self.assertRaises(c.UncertainCharge):
                    c._send(self.client, 28, budget)
                self.assertEqual(budget.spent, Fraction("0.001064"))
                self.assertEqual(budget.pending, 0)
                with self.assertRaises(c.UncertainCharge):
                    c._send(self.client, 28, budget)
                self.create.assert_called_once()

    def test_atomic_reservation_and_no_double_settlement(self):
        def try_reserve(_):
            try:
                return self.budget.reserve(self.ceiling)
            except c.BudgetExceeded:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            handles = [h for h in pool.map(try_reserve, range(16)) if h is not None]
        self.assertEqual(len(handles), 1)
        self.budget.settle(handles[0], Fraction("0.001"))
        with self.assertRaises(ValueError):
            self.budget.settle(handles[0], Fraction("0.001"))
        self.assertEqual(self.budget.pending, 0)
        self.assertEqual(self.budget.spent, Fraction("0.001"))

    def test_overrun_preserves_known_amount(self):
        handle = self.budget.reserve(self.ceiling)
        with self.assertRaises(c.UncertainCharge):
            self.budget.settle(handle, Fraction("0.02"))
        self.assertEqual(self.budget.spent, Fraction("0.02"))
        self.assertTrue(self.budget.blocked)


if __name__ == "__main__":
    unittest.main()
