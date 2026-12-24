"""Exercise the same experiment stages as the guide, with no API or user recordings."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conversation_eval as evaluation
import experiments
from voice_tuning import read_fixture


class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.configs = [
            {"version": f"candidate-{i}", "configured": True, "voice_id": "marin"}
            for i in range(6)
        ]
        self.suite = experiments.conversation_suite()
        self.enterContext(patch.object(evaluation, "load_callers", return_value={}))
        self.socket = self.enterContext(
            patch.object(evaluation, "live_websocket_client")
        )
        self.capture = self.enterContext(
            patch.object(
                evaluation, "replay_conversation", side_effect=self.fake_capture
            )
        )
        self.grader = self.enterContext(patch.object(evaluation, "grade_conversation"))

    @staticmethod
    def fake_capture(config, case, callers, path):
        path.mkdir()
        evaluation.write_json(
            path / "run.json",
            {
                "status": "captured_requires_review",
                "config": config,
                "case": case,
                "turns": [],
            },
        )

    def record(self, split):
        return experiments.capture_split(
            self.root, self.configs, self.suite, self.root / "callers", split=split
        )

    def reopen(self, split):
        return experiments.reopen(self.root, self.configs, self.suite, split=split)

    def test_reopen_selected_splits_once(self):
        for split in experiments.SPLITS:
            self.record(split)
        self.capture.reset_mock()
        paths = {name: self.reopen(name) for name in experiments.SPLITS}
        self.capture.assert_not_called()
        self.grader.assert_not_called()
        settings = experiments.grading_settings("test-evaluator")
        for group in paths.values():
            self.assertEqual(len(group), 24)
            for path in group:
                evaluation.grade_conversation(path, **settings)
        graded = [call.args[0] for call in self.grader.call_args_list]
        self.assertEqual(len(graded), 72)
        self.assertEqual(len(set(graded)), 72)

    def test_only_requested_split_runs_and_validation_preserves_development(self):
        original = self.record("development")
        self.assertFalse((self.root / "heldout").exists())
        self.assertFalse((self.root / "stress").exists())
        self.assertCountEqual(self.reopen("development"), original)
        paths = self.record("heldout")
        self.assertCountEqual(self.reopen("heldout"), paths)
        self.assertCountEqual(self.reopen("development"), original)
        self.assertFalse((self.root / "stress").exists())
        with self.assertRaises(FileExistsError):
            self.record("development")
        self.assertEqual(self.capture.call_count, 48)

    def test_unknown_split_or_missing_client_leaves_folders_available_for_retry(self):
        with self.assertRaises(ValueError):
            self.record("../development")
        self.socket.side_effect = RuntimeError("websocket-client unavailable")
        for name in experiments.SPLITS:
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(RuntimeError, "websocket"),
            ):
                self.record(name)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_conflicting_manifest_stops_before_capture(self):
        self.record("development")
        self.capture.reset_mock()
        self.configs[0]["version"] = "changed"
        with self.assertRaises(ValueError):
            self.reopen("development")
        with self.assertRaises(ValueError):
            self.record("stress")
        self.capture.assert_not_called()

    def test_reopen_skips_missing_incomplete_and_unscheduled_captures(self):
        complete, incomplete, missing, *rest = self.record("heldout")
        (missing / "run.json").unlink()
        path = incomplete / "run.json"
        record = experiments.read_json(path)
        record["status"] = "incomplete"
        evaluation.write_json(path, record)
        extra = complete.parent / "stray-repeat-0"
        extra.mkdir()
        (extra / "run.json").write_bytes((complete / "run.json").read_bytes())
        self.assertCountEqual(self.reopen("heldout"), [complete, *rest])
        self.grader.assert_not_called()

    def test_reopen_rejects_duplicate_schedule_and_wrong_capture(self):
        first = self.record("development")[0]
        path = self.root / "development" / "experiment.json"
        saved = experiments.read_json(path)
        evaluation.write_json(path, {**saved, "schedule": saved["schedule"] * 2})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.reopen("development")
        evaluation.write_json(path, saved)
        path = first / "run.json"
        evaluation.write_json(
            path,
            {
                **experiments.read_json(path),
                "config": self.configs[-1] | {"voice_id": "alien"},
            },
        )
        with self.assertRaisesRegex(ValueError, "differs"):
            self.reopen("development")

    def test_existing_human_decision_stays_byte_identical(self):
        self.record("stress")
        path = self.root / "decision.json"
        original = ' {"status":"human-reviewed", "notes":"Keep العربية"}  \n'
        path.write_bytes(original.encode())
        self.reopen("stress")
        record, state = experiments.initialize_decision(path, {"status": "pending"})
        self.assertEqual((record["status"], state), ("human-reviewed", "existing"))
        self.assertEqual(path.read_bytes(), original.encode())
        self.grader.assert_not_called()

    def test_new_decision_created_once_and_unrun_does_not_create_folders(self):
        path = self.root / "decision.json"
        self.assertFalse(path.exists())
        template = {"status": "pending"}
        self.assertEqual(
            experiments.initialize_decision(path, template), (template, "new")
        )
        before = path.read_bytes()
        self.assertEqual(
            experiments.initialize_decision(path, {}), (template, "existing")
        )
        self.assertEqual(before, path.read_bytes())
        with self.assertRaises(FileNotFoundError):
            self.reopen("development")
        self.assertFalse((self.root / "development").exists())

    def test_documented_stock_prompt_comparison(self):
        recipe = read_fixture("dual_prompt_recipe.json")
        recipe["voice_description_delta_v1"] = ""
        configs, baseline = experiments.matrix(recipe)
        self.assertEqual(baseline, "stock__baseline")
        self.assertEqual([config["voice_id"] for config in configs], ["marin"] * 2)
        self.assertEqual([config["model"] for config in configs], ["gpt-live-1.2"] * 2)
        self.assertNotEqual(configs[0]["system_prompt"], configs[1]["system_prompt"])
        settings = experiments.grading_settings("eval")
        self.assertEqual(settings["rubric"]["version"], evaluation.RUBRIC_VERSION)
        self.assertEqual(
            settings["rubric"],
            json.loads(settings["instructions"].split("## Application rubric\n")[-1]),
        )


if __name__ == "__main__":
    unittest.main()
