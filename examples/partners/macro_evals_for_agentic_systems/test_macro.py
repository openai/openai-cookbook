import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import evaluate
from helpers import data_prep as prep
from helpers import macro_eval_pipeline as pipeline


def trace(**changes):
    return replace(
        prep.Trace(
            "r", "city", ("A to B", "A to B", "B to A"), ("warning",), ("quality",)
        ),
        **changes,
    )


def response(*indices):
    return SimpleNamespace(
        data=[
            SimpleNamespace(
                index=i, embedding=np.eye(1, pipeline.DIMENSIONS, i)[0].tolist()
            )
            for i in indices
        ],
        usage=SimpleNamespace(total_tokens=5),
    )


class TraceTests(unittest.TestCase):
    def test_repeated_or_incomplete_grades_stop_the_join(self):
        inventory = {"a": {"scenario_family": "city"}}
        grade = {
            "run_id": "a",
            "case_type": "city",
            "promptfoo_failed_checks": [],
            "promptfoo_pass": True,
        }
        self.assertEqual(prep.checked_grades(inventory, [grade]), {"a": ()})
        for grades in (
            [],
            [grade, grade],
            [grade | {"run_id": "unknown"}],
            [grade | {"case_type": "other"}],
            [grade | {"promptfoo_pass": False}],
            [grade | {"promptfoo_pass": 1}],
            [
                grade
                | {"promptfoo_failed_checks": ["foo", "foo"], "promptfoo_pass": False}
            ],
        ):
            with self.assertRaises(ValueError):
                prep.checked_grades(inventory, grades)

    def test_unverified_archive_never_opens(self):
        with (
            patch.object(prep, "ARCHIVE_SHA256", "wrong"),
            patch.object(prep, "ZipFile") as zip_file,
            self.assertRaisesRegex(ValueError, "archive"),
        ):
            prep.load_traces()
        zip_file.assert_not_called()

    def test_use_time_for_inspection_only(self):
        run = {"run_id": "r", "trace_id": "x"}
        status = run | {
            "event_type": "status",
            "status": "warning",
            "timestamp": "2026-05-02T08:30:00Z",
        }
        handoff = run | {
            "event_type": "handoff",
            "source_agent": "A",
            "target_agent": "B",
            "timestamp": "2026-05-02T09:00:00+01:00",
        }
        data = {"run": run, "events": [status, handoff]}
        self.assertEqual(
            prep.trace_events(data, run), (("A to B",), ("A to B", "warning"))
        )
        handoff["timestamp"] = "2026-05-02T09:00:00"
        with self.assertRaises(ValueError):
            prep.trace_events(data, run)

    def test_cross_run_events_are_rejected(self):
        run = {"run_id": "x", "trace_id": "t"}
        event = run | {
            "run_id": "y",
            "event_type": "status",
            "timestamp": "2026-05-02T08:30:00Z",
        }
        with self.assertRaisesRegex(ValueError, "event"):
            prep.trace_events({"run": run, "events": [event]}, run)


class PatternTests(unittest.TestCase):
    def test_partial_grading_and_label_count_mismatch_stop_summary(self):
        with self.assertRaises(ValueError):
            pipeline.summarize([trace(), trace(failures=None)], [0, 0])
        with self.assertRaises(ValueError):
            pipeline.summarize([trace()], [])

    def test_noise_retains_failures_but_never_wins(self):
        report = pipeline.summarize([trace(), trace(failures=())], [-1, 0])
        self.assertEqual(report["unclustered"], {"traces": 1, "failed": 1})
        self.assertEqual(report["patterns"], [{"cluster": 0, "traces": 1, "failed": 0}])
        self.assertIsNone(pipeline.summarize([trace()], [-1])["top_pattern"])

    def test_rank_by_failing_orders_without_counting_retries(self):
        group = [
            trace(failures=("one", "two")),
            trace(failures=()),
            trace(failures=()),
            trace(failures=()),
        ]
        report = pipeline.summarize(group, [0, 0, 1, 1])
        self.assertEqual(
            report["patterns"][0], {"cluster": 0, "traces": 2, "failed": 1}
        )
        self.assertEqual(
            report["top_pattern"]["common_handoffs"]["A to B"],
            {"in_pool": 1, "in_group": 2},
        )

    def test_ungraded_runs_rank_by_volume(self):
        report = pipeline.summarize([trace(failures=None)] * 3, [0, 1, 1])
        self.assertEqual(
            report["patterns"][0], {"cluster": 1, "traces": 2, "failed": None}
        )
        self.assertIsNone(report["population"]["failed"])
        self.assertIsNone(report["top_pattern"]["examples"][0]["failed_checks"])

    def test_look_for_a_passing_control_in_the_same_scenario(self):
        group = [
            trace(),
            trace(run_id="x", scenario="other", failures=()),
            trace(run_id="y", failures=()),
        ]
        inspected = pipeline.inspect_group(group)
        self.assertEqual([x["run_id"] for x in inspected["examples"]], ["r", "y"])

    def test_find_matched_pair_across_all_failures(self):
        group = [
            trace(run_id="a", scenario="return"),
            trace(run_id="b", scenario="delivery"),
            trace(run_id="c", scenario="delivery", failures=()),
        ]
        for order in permutations(group):
            report = pipeline.summarize(list(order), [0, 0, 0])
            examples = report["top_pattern"]["examples"]
            self.assertEqual([x["run_id"] for x in examples], ["b", "c"])
            self.assertEqual(report["population"], {"traces": 3, "failed": 2})
            self.assertEqual(
                report["patterns"], [{"cluster": 0, "traces": 3, "failed": 2}]
            )

    def test_control_fallback_stays_within_cluster(self):
        group = [
            trace(run_id="a", scenario="return"),
            trace(run_id="b", scenario="delivery", failures=()),
            trace(run_id="c", scenario="return", failures=()),
            trace(run_id="d", scenario="delivery"),
        ]
        report = pipeline.summarize(group, [0, 0, 1, -1])
        examples = report["top_pattern"]["examples"]
        self.assertEqual([x["run_id"] for x in examples], ["a", "b"])

    def test_matching_pair_ties_use_run_ids(self):
        group = [
            trace(run_id="a", scenario="return"),
            trace(run_id="b", scenario="delivery"),
            trace(run_id="c", scenario="delivery", failures=()),
            trace(run_id="d", scenario="return", failures=()),
            trace(run_id="e", scenario="return", failures=()),
        ]
        for order in permutations(group):
            examples = pipeline.inspect_group(list(order))["examples"]
            self.assertEqual([x["run_id"] for x in examples], ["a", "d"])


class EmbeddingTests(unittest.TestCase):
    def test_only_directed_handoff_counts_leave_the_process(self):
        samples = [
            trace(),
            trace(
                run_id="private",
                failures=(),
                scenario="other",
                handoffs=("B to A", "A to B", "A to B"),
            ),
        ]
        self.assertEqual(pipeline.signatures(samples), ["A to B (2); B to A (1)"] * 2)

    def test_deduplicate_then_restore_original_order(self):
        client = Mock()
        client.embeddings.create.return_value = response(1, 0)
        vectors, tokens = pipeline.embed(["a", "b", "a"], client)
        self.assertEqual(client.embeddings.create.call_args.kwargs["input"], ["a", "b"])
        self.assertEqual(vectors.argmax(axis=1).tolist(), [0, 1, 0])
        self.assertEqual(tokens, 5)

    def test_batch_boundaries(self):
        client = Mock()
        client.embeddings.create.side_effect = [response(*range(64)), response(0)]
        values, tokens = pipeline.embed([str(i) for i in range(65)], client)
        self.assertEqual((tokens, values.shape), (10, (65, pipeline.DIMENSIONS)))

    def test_incomplete_or_duplicate_embeddings(self):
        client = Mock()
        for result in (response(0), response(0, 0), response(1, 2)):
            client.embeddings.create.return_value = result
            with self.assertRaisesRegex(ValueError, "index"):
                pipeline.embed(["a", "b"], client)

    def test_invalid_vectors(self):
        client = Mock()
        for invalid in (
            [],
            [0.0] * pipeline.DIMENSIONS,
            [float("nan")] * pipeline.DIMENSIONS,
        ):
            result = response(0)
            result.data[0].embedding = invalid
            client.embeddings.create.return_value = result
            with self.assertRaises(ValueError):
                pipeline.embed(["a"], client)

    def test_live_requires_a_key_and_exact_flag(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            self.assertRaisesRegex(SystemExit, "OPENAI_API_KEY"),
        ):
            evaluate.evaluate(live=True)
        with (
            patch("sys.argv", ["evaluate.py", "--l"]),
            patch("evaluate.evaluate") as run,
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            evaluate.main()
        run.assert_not_called()


class BundledDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.traces, cls.errors = prep.load_traces()
        cls.labels, cls.tokens = pipeline.cluster(cls.traces)

    def test_saved_grades_do_not_change_clusters(self):
        stripped = [replace(t, failures=None, scenario="hidden") for t in self.traces]
        self.assertEqual(pipeline.cluster(stripped)[0], self.labels)
        self.assertEqual(
            pipeline.signatures(stripped), pipeline.signatures(self.traces)
        )

    def test_offline_command_covers_every_order(self):
        out = io.StringIO()
        with (
            patch.object(
                evaluate, "load_traces", return_value=(self.traces, self.errors)
            ),
            patch("sys.argv", ["evaluate.py"]),
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            redirect_stdout(out),
        ):
            evaluate.main()
        result = json.loads(out.getvalue())
        self.assertEqual(
            (
                result["runner_errors"],
                result["embedding_tokens"],
                result["distinct_signatures"],
            ),
            (8, 0, 273),
        )
        self.assertEqual(result["population"], {"traces": 992, "failed": 539})
        self.assertTrue(result["patterns"])
        groups = [*result["patterns"], result["unclustered"]]
        for metric, value in result["population"].items():
            self.assertEqual(sum(g[metric] for g in groups), value)
        self.assertEqual(sum(len(t.handoffs) for t in self.traces), 25948)


if __name__ == "__main__":
    unittest.main()
