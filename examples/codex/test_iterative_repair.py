"""Run the same local checks as the paid repair loop, with scripted decisions."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "iterative_repair"))
import repair  # noqa: E402
from cases import CASES, build_script  # noqa: E402

PASS = dict.fromkeys(repair.RUBRIC, True) | {"remaining": []}


def choose(edit):
    return {"finding": "An outdated example.", "edit": edit}


class RepairTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="repair tests ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "results"

    def test_repair_only_unfinished_cases(self):
        replies = Mock(
            side_effect=[
                choose("query_points"),
                PASS,
                choose("eval_requests"),
                choose("chat_model"),
                choose("score_locally"),
                PASS,
                choose("responses_tool"),
                choose("show_retrieval"),
                PASS,
            ]
        )
        progress = io.StringIO()
        with (
            redirect_stdout(progress),
            patch("subprocess.run", wraps=subprocess.run) as launch,
        ):
            self.assertTrue(repair.run(self.root, replies))
        self.assertEqual(
            progress.getvalue().splitlines(),
            [f"Pass {n}: {n}/3 passed" for n in (1, 2, 3)],
        )
        scoring = self.root / CASES[1].name / "pass-1" / "record.json"
        issues = json.loads(scoring.read_text(encoding="utf-8"))["remaining"]
        self.assertTrue(issues)
        self.assertIn(
            f"Previous checks: {json.dumps(issues)}\n",
            replies.call_args_list[4].args[0],
        )
        self.assertEqual(launch.call_count, 6)
        for call in launch.call_args_list:
            self.assertEqual(call.kwargs["env"], {})
            self.assertEqual(call.args[0], [sys.executable, "-I", "-S", "-"])
        for case in CASES:
            attempts = sorted((self.root / case.name).glob("pass-*"))
            self.assertEqual(len(attempts), len(case.edits))
            last = attempts[-1]
            record = json.loads((last / "record.json").read_text(encoding="utf-8"))
            self.assertTrue(record["passed"])
            self.assertEqual(record["output"], case.expected)
            self.assertEqual(
                (last / "example.py").read_text(encoding="utf-8"),
                build_script(case, case.edits),
            )

    def test_can_score_answers_before_building_requests(self):
        case = CASES[1]
        ask = Mock(return_value=PASS)
        output, issues = repair.validate(case, ["score_locally"], ask)
        self.assertIn("2 answers, 1 correct", output)
        self.assertNotIn("requests", output)
        self.assertTrue(issues)
        ask.assert_not_called()
        output, issues = repair.validate(case, ["score_locally", "eval_requests"], ask)
        self.assertEqual(output, case.expected)
        self.assertFalse(issues)
        ask.assert_called_once()

    def test_unknown_or_cross_case_patch_cannot_run(self):
        with patch("subprocess.run") as launch:
            with self.assertRaises(ValueError):
                repair.run(self.root, Mock(return_value=choose("../../other")))
            with self.assertRaises(ValueError):
                build_script(CASES[0], ["chat_model"])
            launch.assert_not_called()

    def test_bad_suggestions_stop_at_budget(self):
        ask = Mock(return_value=choose("chat_model"))
        with redirect_stdout(io.StringIO()):
            self.assertFalse(repair.run(self.root, ask, limit=2))
        self.assertEqual(ask.call_count, 6)
        for record in self.root.glob("*/*/record.json"):
            self.assertFalse(json.loads(record.read_text(encoding="utf-8"))["passed"])

    def test_judge_cannot_override_failed_execution_or_output(self):
        ask = Mock(return_value=PASS)
        case = CASES[0]
        for status, output in [(1, case.expected), (0, "")]:
            with (
                self.subTest(status=status),
                patch(
                    "subprocess.run",
                    return_value=subprocess.CompletedProcess([], status, output, ""),
                ),
            ):
                _, issues = repair.validate(case, case.edits, ask)
                self.assertTrue(issues)
        ask.assert_not_called()

    def test_incomplete_contradictory_or_negative_judgment_cannot_pass(self):
        case = CASES[0]
        for judgment in (
            {"remaining": []},
            PASS | {"local_setup": 1},
            PASS | {"lesson_preserved": False},
            PASS | {"remaining": ["Fix setup."]},
        ):
            with self.subTest(judgment=judgment):
                _, issues = repair.validate(
                    case, case.edits, Mock(return_value=judgment)
                )
                self.assertTrue(issues)

    def test_rejected_final_edit_is_saved_for_human_review(self):
        ask = Mock(
            side_effect=[
                choose("query_points"),
                PASS | {"remaining": ["Recheck setup."]},
            ]
        )
        with self.assertRaisesRegex(RuntimeError, "record.json"):
            repair.run(self.root, ask)
        self.assertEqual(ask.call_count, 2)
        record = next(self.root.glob("*/*/record.json"))
        self.assertFalse(json.loads(record.read_text(encoding="utf-8"))["passed"])

    def test_changed_fixture_never_executes(self):
        with (
            patch.object(Path, "read_text", return_value='{"cells": []}'),
            patch("subprocess.run") as launch,
        ):
            with self.assertRaisesRegex(ValueError, "changed fixture"):
                repair.run(self.root, Mock())
            launch.assert_not_called()

    def test_live_opt_in_and_fresh_directory(self):
        ask = Mock()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            repair.main(["--out", str(self.root)])
        self.assertFalse(self.root.exists())
        self.root.mkdir()
        with self.assertRaises(FileExistsError):
            repair.run(self.root, ask)
        ask.assert_not_called()

    def test_only_codex_gets_its_key_and_no_stale_answer(self):
        def command(argv, **kwargs):
            self.assertEqual(argv[0], str(self.root / "tools with spaces" / "codex"))
            self.assertIn("read-only", argv)
            self.assertEqual(
                {argv[i + 1] for i, v in enumerate(argv) if v == "--disable"},
                {"shell_tool", "unified_exec", "plugins", "apps"},
            )
            self.assertEqual(kwargs["env"]["CODEX_API_KEY"], "test-cli")
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            self.assertNotIn("OTHER_SECRET", kwargs["env"])
            self.assertNotIn("test-cli", argv)
            if kwargs["input"] == "first":
                (kwargs["cwd"] / "answer.json").write_text(
                    json.dumps(choose("query_points")), encoding="utf-8"
                )
            return subprocess.CompletedProcess(argv, 0)

        with (
            patch.dict(
                os.environ,
                {
                    "CODEX_API_KEY": "test-cli",
                    "OPENAI_API_KEY": "test-api",
                    "OTHER_SECRET": "test-other",
                },
            ),
            patch(
                "shutil.which",
                return_value=str(self.root / "tools with spaces" / "codex"),
            ),
            patch("subprocess.run", side_effect=command),
        ):
            self.assertEqual(
                repair.ask_codex("first", repair.REVIEW), choose("query_points")
            )
            with self.assertRaisesRegex(RuntimeError, "no answer"):
                repair.ask_codex("second", repair.REVIEW)


if __name__ == "__main__":
    unittest.main()
