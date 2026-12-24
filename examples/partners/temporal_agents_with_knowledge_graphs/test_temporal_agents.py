"""Temporal boundaries, extraction contracts and complete CLI paths, offline."""

import io
import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import temporal_agents as demo
from graph import (
    Extraction,
    balances_for,
    index_facts,
    issuer_for,
    load_examples,
    populate,
)

BEFORE, AFTER = demo.DATES


def result(parsed):
    return SimpleNamespace(status="completed", output_parsed=parsed)


def call(name, **args):
    item = SimpleNamespace(
        type="function_call",
        call_id=name,
        name=name,
        arguments=json.dumps(args),
        model_dump=lambda **kwargs: {"type": "function_call", "name": name},
    )
    return SimpleNamespace(status="completed", output=[item])


def citations(latest, previous):
    return demo.Citations(
        issuer="AMD", launch_source="s3", latest_source=latest, previous_source=previous
    )


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.excerpts, self.labels = load_examples(demo.HERE)
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))

    def test_future_update_does_not_change_an_earlier_answer(self):
        populate(self.db, self.excerpts, self.labels)
        with closing(sqlite3.connect(":memory:")) as old:
            earlier = [s for s in self.excerpts if s.reported_on <= BEFORE]
            facts = [
                f for f in self.labels.facts if f.source in {s.source for s in earlier}
            ]
            populate(old, earlier, Extraction(facts=facts))
            self.assertEqual(demo.compare(old, BEFORE), demo.compare(self.db, BEFORE))
            self.assertEqual(
                balances_for(old, "AMD", BEFORE), balances_for(self.db, "AMD", BEFORE)
            )
        self.assertIsNone(balances_for(self.db, "AMD", BEFORE)[0]["superseded_on"])

    def test_new_balance_takes_effect_on_report_day(self):
        populate(self.db, self.excerpts, self.labels)
        self.assertEqual(
            [r["source"] for r in balances_for(self.db, "AMD", BEFORE)], ["s4", "s1"]
        )
        now = balances_for(self.db, "AMD", AFTER)
        self.assertEqual([r["usd_millions"] for r in now], [1360, 1380])
        self.assertIsNone(now[0]["superseded_on"])
        self.assertEqual(now[1]["superseded_on"], AFTER.isoformat())

    def test_arrival_order_cannot_change_history(self):
        self.labels.facts.reverse()
        populate(self.db, list(reversed(self.excerpts)), self.labels)
        self.assertEqual([demo.compare(self.db, day) for day in demo.DATES], demo.run())

    def test_no_lookahead_on_launch(self):
        populate(self.db, self.excerpts, self.labels)
        day = date(2017, 7, 25)
        with self.assertRaises(LookupError):
            issuer_for(self.db, "EPYC", day - timedelta(days=1))
        self.assertEqual(issuer_for(self.db, "epyc", day)["source"], "s3")

    def test_launch_requires_a_whole_product_token(self):
        source = next(s for s in self.excerpts if s.source == "s3")
        source.excerpt = "We launched the (AZ70) family."
        launch = index_facts(self.labels)["s3"]
        for partial in ("AZ7", "Z70"):
            with (
                self.subTest(partial=partial),
                closing(sqlite3.connect(":memory:")) as db,
            ):
                launch.product = partial
                with self.assertRaisesRegex(ValueError, "product mentioned"):
                    populate(db, self.excerpts, self.labels)
                with self.assertRaises(LookupError):
                    issuer_for(db, partial, AFTER)

        launch.product = "AZ70"
        populate(self.db, self.excerpts, self.labels)
        self.assertEqual(issuer_for(self.db, "AZ70", AFTER)["source"], "s3")

    def test_one_number_is_not_a_trend(self):
        populate(self.db, self.excerpts, self.labels)
        with self.assertRaises(LookupError):
            balances_for(self.db, "AMD", date(2017, 5, 1))

    def test_forecasts_and_other_issuers_never_enter_the_trend(self):
        populate(self.db, self.excerpts, self.labels)
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM balances").fetchone()[0], 3
        )
        for ticker in ("NVDA", "AMD' OR 1=1 --"):
            with self.assertRaises(LookupError):
                balances_for(self.db, ticker, AFTER)

    def test_ambiguous_same_day_updates_roll_back(self):
        old = next(s for s in self.excerpts if s.source == "s4")
        latest = next(s for s in self.excerpts if s.source == "s6")
        latest.reported_on = old.reported_on
        with self.assertRaises(sqlite3.IntegrityError):
            populate(self.db, self.excerpts, self.labels)
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM balances").fetchone()[0], 0
        )

    def test_duplicate_or_missing_ids_fail(self):
        self.labels.facts.append(self.labels.facts[0])
        with self.assertRaises(ValueError):
            index_facts(self.labels)
        self.labels.facts.pop()
        with self.assertRaises(ValueError):
            populate(self.db, self.excerpts[:-1], self.labels)

    def test_malformed_edges_fail(self):
        for source, field, value in [
            ("s3", "product", "not in source"),
            ("s5", "usd_millions", 42),
            ("s4", "usd_millions", -1),
        ]:
            with (
                self.subTest(source=source),
                closing(sqlite3.connect(":memory:")) as db,
            ):
                batch = self.labels.model_copy(deep=True)
                setattr(index_facts(batch)[source], field, value)
                with self.assertRaises(ValueError):
                    populate(db, self.excerpts, batch)


class ResponseTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.sources, self.batch = load_examples(demo.HERE)
        self.client.responses.parse.side_effect = [
            result(self.batch),
            result(citations("s4", "s1")),
            result(citations("s6", "s4")),
        ]
        self.client.responses.create.side_effect = [
            call("find_issuer", product="EPYC"),
            call("find_balances", issuer="AMD"),
            call("find_issuer", product="epyc"),
            call("find_balances", issuer="AMD"),
        ]

    def test_complete_loop_checks_citations_and_excludes_labels(self):
        self.assertEqual(demo.run(self.client), demo.run())
        parse = self.client.responses.parse
        create = self.client.responses.create
        self.assertEqual((parse.call_count, create.call_count), (3, 4))
        inputs = json.loads(parse.call_args_list[0].kwargs["input"])
        self.assertEqual(inputs, [x.model_dump(mode="json") for x in self.sources])
        for request in parse.call_args_list + create.call_args_list:
            self.assertFalse(request.kwargs["store"])
            self.assertEqual(request.kwargs["model"], demo.MODEL)
        first = parse.call_args_list[1].kwargs["input"]
        self.assertNotIn("s6", json.dumps(first))
        self.assertNotIn(AFTER.isoformat(), json.dumps(first))
        self.assertEqual(
            [i["call_id"] for i in first if i.get("type") == "function_call_output"],
            ["find_issuer", "find_balances"],
        )

    def test_launch_requires_one_product_token_and_a_source_match(self):
        for product in ("EPYC family", "AMD EPYC", "epyc", "EPYC "):
            raw = self.batch.model_dump()
            launch = next(f for f in raw["facts"] if f["source"] == "s3")
            launch["product"] = product
            with self.subTest(product=product), self.assertRaises(ValueError):
                Extraction.model_validate(raw)
        index_facts(self.batch)["s3"].product = "AMD"
        with self.assertRaisesRegex(ValueError, "reviewed facts"):
            demo.run(self.client)
        self.client.responses.create.assert_not_called()

    def test_hallucinated_amount_stops_before_retrieval(self):
        index_facts(self.batch)["s4"].usd_millions = 14
        with self.assertRaisesRegex(ValueError, "reviewed facts"):
            demo.run(self.client)
        self.client.responses.create.assert_not_called()

    def test_future_citation_fails_the_earlier_query(self):
        self.client.responses.parse.side_effect = [
            result(self.batch),
            result(citations("s6", "s4")),
        ]
        with self.assertRaisesRegex(ValueError, "different evidence"):
            demo.run(self.client)

    def test_missing_or_incomplete_extraction(self):
        for reply in (
            result(None),
            SimpleNamespace(status="incomplete", output_parsed=self.batch),
        ):
            self.client.responses.parse.side_effect = [reply]
            with self.assertRaisesRegex(ValueError, "complete structured"):
                demo.run(self.client)
        self.client.responses.create.assert_not_called()

    def test_only_expected_lookups_can_read_the_graph(self):
        for bad in (
            call("find_issuer", product="other"),
            call("find_issuer", product="EPYC", as_of="2099"),
            call("query", sql="SELECT 1"),
            SimpleNamespace(status="completed", output=[]),
        ):
            self.client.responses.create.side_effect = [bad]
            with (
                patch("temporal_agents.issuer_for") as read,
                self.assertRaises(ValueError),
            ):
                demo.compare(None, BEFORE, self.client)
            read.assert_not_called()

    def test_default_command_is_offline_and_computes_differences(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="unused"),
            patch("temporal_agents.OpenAI") as api,
            patch.object(sys, "argv", ["temporal_agents.py"]),
            redirect_stdout(io.StringIO()) as out,
        ):
            demo.main()
        api.assert_not_called()
        self.assertIn(
            "Q1 2017 1,410 [s1] → Q2 2017 1,380 [s4] | change -30", out.getvalue()
        )
        self.assertIn(
            "Q2 2017 1,380 [s4] → Q3 2017 1,360 [s6] | change -20", out.getvalue()
        )

    def test_missing_key_and_partial_live_flag(self):
        for flag, key in [("--live", ""), ("--li", "unused")]:
            with (
                patch.dict(os.environ, OPENAI_API_KEY=key),
                patch.object(sys, "argv", ["temporal_agents.py", flag]),
                patch("temporal_agents.OpenAI") as api,
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                demo.main()
            api.assert_not_called()

    def test_api_errors_dont_leak_data_or_partial_answers(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="unused"),
            patch.object(sys, "argv", ["temporal_agents.py", "--live"]),
            patch("temporal_agents.OpenAI") as api,
            redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as err,
        ):
            api.return_value.__enter__.return_value.responses.parse.side_effect = (
                demo.OpenAIError("hidden data")
            )
            demo.main()
        self.assertNotIn("hidden data", str(err.exception))
        self.assertEqual(out.getvalue(), "")
        api.assert_called_once_with(timeout=60, max_retries=0)
