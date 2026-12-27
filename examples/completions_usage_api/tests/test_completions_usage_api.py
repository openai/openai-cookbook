"""Exercise both pages without making a network request."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import report  # noqa: E402


def page(offset, rows=None, *, since=0, **overrides):
    start = since + offset * report.DAY
    bucket = {
        "start_time": start,
        "end_time": start + report.DAY,
        "results": rows or [],
    }
    body = {
        "data": [bucket],
        "has_more": offset == 0,
        "next_page": "second" if offset == 0 else None,
    }
    return SimpleNamespace(content=json.dumps(body | overrides).encode())


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.sdk = self.enterContext(patch.object(report, "OpenAI"))
        self.enterContext(patch.object(report, "DefaultHttpxClient"))

    def test_fixture(self):
        with redirect_stdout(io.StringIO()) as output:
            report.main([])
        data = json.loads(output.getvalue())
        self.assertEqual(data["requests_by_model"], {"example-a": 6, "example-b": 1})
        self.assertEqual(
            data["days"]["2026-01-01"],
            {"input_tokens": 300, "output_tokens": 90, "usd": "0.30"},
        )
        self.assertEqual(data["usd_by_line_item"]["Output"], "0.28")
        self.assertEqual(data["total_usd"], "0.355")
        self.sdk.assert_not_called()

    def test_empty_daily_results_preserve_both_days_and_filters(self):
        for group, field in [("model", "models"), ("line_item", "line_items")]:
            fetch = Mock(side_effect=[page(0), page(1)])
            self.assertEqual(
                report.fetch_days(fetch, 0, group, None),
                {"1970-01-01": [], "1970-01-02": []},
            )
            first, second = fetch.call_args_list
            self.assertEqual(first.kwargs[field], [report.TEST_FILTER])
            self.assertNotIn("page", first.kwargs)
            self.assertEqual(second.kwargs, first.kwargs | {"page": "second"})

    def test_project_scope_and_data_on_both_pages(self):
        record = {
            "project_id": "proj_test",
            "model": "example",
            "num_model_requests": 1,
            "input_tokens": 3,
            "output_tokens": 4,
        }
        fetch = Mock(side_effect=[page(0, [record]), page(1, [record])])
        usage = report.fetch_days(fetch, 0, "model", "proj_test")
        for request in fetch.call_args_list:
            self.assertEqual(request.kwargs["project_ids"], ["proj_test"])
            self.assertEqual(request.kwargs["group_by"], ["model", "project_id"])
        self.assertEqual(
            report.summarize(usage, {k: [] for k in usage})["requests_by_model"],
            {"example": 2},
        )

    def test_cli_paginates_independently_over_two_complete_utc_days(self):
        start = int(datetime(2028, 2, 28, tzinfo=UTC).timestamp())
        end = int(datetime(2028, 3, 1, tzinfo=UTC).timestamp())
        project = "proj_test"
        usage = {
            "project_id": project,
            "model": "example",
            "num_model_requests": 1,
            "input_tokens": 3,
            "output_tokens": 4,
        }
        charge = {"project_id": project, "amount": {"currency": "usd", "value": 0.2}}
        credit = {"project_id": project, "amount": {"currency": "usd", "value": -0.05}}
        api = self.sdk.return_value.__enter__.return_value.admin.organization.usage.with_raw_response
        for now, repeat in [(end, False), (end + report.DAY - 1, False), (end, True)]:
            api.reset_mock()
            api.completions.side_effect = [
                page(0, [usage], since=start, next_page="usage-next"),
                page(1, [usage, usage], since=start),
            ]
            api.costs.side_effect = [
                page(0, [charge], since=start, next_page="costs-next"),
                page(1, [credit], since=start - report.DAY if repeat else start),
            ]
            with (
                self.subTest(now=now, repeat=repeat),
                patch.dict("os.environ", OPENAI_ADMIN_KEY="example"),
                patch.object(report, "datetime", wraps=datetime) as clock,
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
            ):
                clock.now.return_value = datetime.fromtimestamp(now, UTC)
                args = ["--live", "--project-id", project]
                if repeat:
                    with self.assertRaises(SystemExit) as stop:
                        report.main(args)
                    self.assertEqual(stop.exception.code, 2)
                    self.assertIn("No report produced", err.getvalue())
                    self.assertEqual(out.getvalue(), "")
                else:
                    report.main(args)
                    data = json.loads(out.getvalue())
                    self.assertEqual(list(data["days"]), ["2028-02-28", "2028-02-29"])
                    self.assertEqual(data["requests_by_model"], {"example": 3})
                    self.assertEqual(data["total_usd"], "0.15")
                clock.now.assert_called_once_with(UTC)
                for fetch, cursor in [
                    (api.completions, "usage-next"),
                    (api.costs, "costs-next"),
                ]:
                    self.assertEqual(fetch.call_count, 2)
                    first, second = fetch.call_args_list
                    self.assertEqual(first.kwargs["start_time"], start)
                    self.assertEqual(first.kwargs["end_time"], end)
                    self.assertEqual(first.kwargs["project_ids"], [project])
                    self.assertNotIn("page", first.kwargs)
                    self.assertEqual(second.kwargs, first.kwargs | {"page": cursor})

    def test_failed_second_page(self):
        for status in (429, 500):
            fetch = Mock(side_effect=[page(0), OSError(str(status))])
            with self.assertRaisesRegex(OSError, str(status)):
                report.fetch_days(fetch, 0, "model", None)
            self.assertEqual(fetch.call_count, 2)

    def test_inconsistent_pages(self):
        for pages in [
            [page(0, next_page=None)],
            [page(0), page(0)],
            [page(0), page(1, has_more=True, next_page="second")],
            [page(0), page(1, data=[])],
        ]:
            with self.assertRaises(ValueError):
                report.fetch_days(Mock(side_effect=pages), 0, "line_item", None)

    def test_refuses_unexpected_records(self):
        for project in ("proj_expected", None):
            fetch = Mock(return_value=page(0, [{"project_id": "proj_unexpected"}]))
            with self.assertRaises(ValueError):
                report.fetch_days(fetch, 0, "model", project)

    def test_preserves_decimal_precision_across_pages(self):
        record = {
            "project_id": "proj_test",
            "amount": {"currency": "usd", "value": 0.1},
        }
        costs = report.fetch_days(
            Mock(side_effect=[page(0, [record]), page(1, [record, record])]),
            0,
            "line_item",
            "proj_test",
        )
        data = report.summarize({k: [] for k in costs}, costs)
        self.assertEqual(data["total_usd"], "0.3")
        self.assertEqual(data["usd_by_line_item"], {"(unspecified)": "0.3"})

    def test_invalid_amount_or_different_currency(self):
        for currency, value in [
            ("eur", 2),
            ("usd", None),
            ("usd", Decimal("NaN")),
            ("usd", True),
        ]:
            with self.assertRaises(ValueError):
                report.summarize(
                    {"day": []},
                    {"day": [{"amount": {"currency": currency, "value": value}}]},
                )

    def test_missing_day_or_invalid_count(self):
        with self.assertRaises(ValueError):
            report.summarize({"today": []}, {"yesterday": []})
        for value in [-1, True, 0.5]:
            with self.assertRaises(ValueError):
                report.count({"input_tokens": value}, "input_tokens")

    def test_requires_explicit_access(self):
        with patch.dict("os.environ", {}, clear=True), redirect_stderr(io.StringIO()):
            for args in (
                ["--live"],
                ["--project-id", "proj_test"],
                ["--live", "--project-id", ""],
                ["--l"],
            ):
                with self.assertRaises(SystemExit):
                    report.main(args)
        self.sdk.assert_not_called()

    def test_failed_costs_never_print_partial_results_or_error_details(self):
        with (
            patch.dict("os.environ", OPENAI_ADMIN_KEY="example"),
            patch.object(
                report,
                "fetch_days",
                side_effect=[{"day": []}, OSError("private error detail")],
            ) as fetch,
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit),
        ):
            report.main(["--live"])
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("private", err.getvalue())
        self.assertNotIn("example", err.getvalue())
        self.assertEqual(
            self.sdk.call_args.kwargs["base_url"], "https://api.openai.com/v1"
        )
        self.assertEqual(self.sdk.call_args.kwargs["max_retries"], 0)
