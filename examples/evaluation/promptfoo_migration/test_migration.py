import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import verify


def rows(live=False):
    results = []
    for case, test in zip(verify.CASES, verify.config(live)["tests"], strict=True):
        passed = live or case.passed
        prompt = (
            verify.PROMPT.replace("{{request}}", case.request)
            if live
            else case.saved_answer
        )
        results.append(
            {
                "testCase": test,
                "provider": {"id": verify.PROVIDER if live else "echo"},
                "prompt": {"raw": prompt},
                "response": {
                    "output": case.expected if live else case.saved_answer,
                    "cached": False,
                    "tokenUsage": {"total": 20 if live else 0},
                },
                "success": passed,
                "failureReason": 0 if passed else 1,
                "gradingResult": {
                    "pass": passed,
                    "componentResults": [
                        {"pass": passed, "assertion": test["assert"][0].copy()}
                    ],
                },
            }
        )
    return results


class MigrationTests(unittest.TestCase):
    def test_replay_preserves_the_negative_control_in_any_order(self):
        self.assertEqual(
            verify.reconcile(rows()[::-1], False),
            {"parcel": True, "refund": True, "move": False},
        )

    def test_live_sends_only_the_request_as_a_variable(self):
        config = verify.config(True)
        self.assertEqual(config["providers"][0]["id"], "openai:responses:gpt-6-luna")
        self.assertIs(config["providers"][0]["config"]["store"], False)
        self.assertEqual(config["prompts"], [verify.PROMPT])
        for case, test in zip(verify.CASES, config["tests"], strict=True):
            self.assertEqual(test["vars"], {"request": case.request})
        self.assertEqual(sum(verify.reconcile(rows(True), True).values()), 3)

    def test_equal_totals_can_hide_replaced_cases(self):
        for replacement in ("parcel", "new"):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                data = rows()
                data[1]["testCase"]["metadata"]["case_id"] = replacement
                verify.reconcile(data, False)

    def test_incomplete_results(self):
        for data in ([], rows()[:2], rows() + rows()[:1]):
            with self.assertRaises(ValueError):
                verify.reconcile(data, False)

    def test_a_missing_grader_or_an_extra_grader_is_a_new_eval(self):
        for count in (0, 2):
            data = rows()
            data[0]["gradingResult"]["componentResults"] *= count
            with self.assertRaises(ValueError):
                verify.reconcile(data, False)

    def test_changed_grader_cannot_hide_behind_a_matching_grade(self):
        data = rows()
        data[1]["gradingResult"]["componentResults"][0]["assertion"]["type"] = (
            "contains"
        )
        with self.assertRaises(ValueError):
            verify.reconcile(data, False)

    def test_reject_changed_inputs_and_provider(self):
        for field, name in (
            ("provider", "id"),
            ("prompt", "raw"),
            ("testCase", "vars"),
        ):
            data = rows(True)
            data[0][field][name] = "changed"
            with self.assertRaises(ValueError):
                verify.reconcile(data, True)

    def test_provider_errors_are_not_failed_assertions(self):
        data = rows()
        data[-1]["failureReason"] = 2
        with self.assertRaises(ValueError):
            verify.reconcile(data, False)

    def test_live_rejects_empty_cached_or_errored_answers(self):
        for change in (
            {"output": " "},
            {"error": "timeout"},
            {"cached": True},
            {"isRefusal": True},
            {"tokenUsage": {"total": 0}},
        ):
            data = rows(True)
            data[1]["response"].update(change)
            with self.assertRaises(ValueError):
                verify.reconcile(data, True)

    def test_old_grade_must_match_the_replay(self):
        changed = (*verify.CASES[:-1], verify.CASES[-1]._replace(passed=True))
        with patch.object(verify, "CASES", changed), self.assertRaises(ValueError):
            verify.reconcile(rows(), False)

    def test_unexpected_pass_is_not_a_valid_replay(self):
        data = rows()
        data[-1]["response"]["output"] = "ADDRESS"
        with self.assertRaises(ValueError):
            verify.reconcile(data, False)

    def test_abbreviated_flag_cannot_trigger_paid_requests(self):
        with (
            patch("sys.argv", ["verify.py", "--l"]),
            patch.object(verify, "compare") as compare,
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as exit_code,
        ):
            verify.main()
        self.assertEqual(exit_code.exception.code, 2)
        compare.assert_not_called()

    def test_unchanged_failure_stays_visible(self):
        summary = io.StringIO()
        with (
            patch.object(verify, "run", return_value={"move": False}),
            redirect_stdout(summary),
            self.assertRaises(SystemExit),
        ):
            verify.compare(True)
        self.assertIn("move still failing", summary.getvalue())

    def test_replay_failure_stops_before_live(self):
        with (
            patch.object(verify, "run", side_effect=ValueError) as run,
            self.assertRaises(ValueError),
        ):
            verify.compare(True)
        run.assert_called_once_with(False)

    def test_cli_checks_each_exit_status_before_reporting_success(self):
        replay = "Replay matched all 3 saved grades (2 passed)."
        cases = [
            ((100, 0), [replay, "Live: 3/3 passed.", "move improved"]),
            ((0,), []),  # A replay with a failed grade cannot exit successfully.
            ((100, 100), [replay]),  # All fresh grades passed, so 100 is invalid.
        ]

        def promptfoo(args, *, cwd, env, **kwargs):
            index = process.call_count - 1
            self.assertLess(index, len(codes), "Unexpected Promptfoo invocation")
            live = index == 1
            self.assertEqual(
                json.loads((cwd / "suite.json").read_text()), verify.config(live)
            )
            self.assertEqual(env.get("OPENAI_API_KEY"), "unused" if live else None)
            (cwd / "report.json").write_text(
                json.dumps({"results": {"results": rows(live)}})
            )
            return unittest.mock.Mock(returncode=codes[index])

        for codes, expected in cases:
            output = io.StringIO()
            with (
                self.subTest(codes=codes),
                patch("sys.argv", ["verify.py", "--live"]),
                patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}),
                patch("verify.shutil.which", return_value="node"),
                patch.object(Path, "is_file", return_value=True),
                patch("verify.subprocess.run", side_effect=promptfoo) as process,
                redirect_stdout(output),
            ):
                if codes == (100, 0):
                    verify.main()
                else:
                    with self.assertRaisesRegex(SystemExit, "Incomplete comparison"):
                        verify.main()
                self.assertEqual(process.call_count, len(codes))
                self.assertEqual(output.getvalue().splitlines(), expected)

    def test_regression_fails_even_if_aggregate_is_unchanged(self):
        output = io.StringIO()
        with (
            patch.object(
                verify,
                "run",
                side_effect=[{"a": True, "b": False}, {"a": False, "b": True}],
            ),
            redirect_stdout(output),
            self.assertRaises(SystemExit),
        ):
            verify.compare(True)
        self.assertIn("a regressed", output.getvalue())
        self.assertIn("b improved", output.getvalue())

    def test_only_live_runner_receives_https_settings(self):
        network = {
            "HTTPS_PROXY": "http://proxy.example:8080",
            "NO_PROXY": "internal.example",
            "NODE_EXTRA_CA_CERTS": "/path/to/ca.pem",
        }
        blocked = {
            "NODE_OPTIONS": "--require=untrusted.js",
            "NODE_TLS_REJECT_UNAUTHORIZED": "0",
            "OPENAI_BASE_URL": "https://other.example",
            "OPENAI_ADMIN_KEY": "unused",
        }
        lowercase = {k.lower(): v for k, v in network.items() if "PROXY" in k}
        for live in (False, True):
            for settings in (network, lowercase):
                parent = {**settings, **blocked, "OPENAI_API_KEY": "test"}
                with (
                    self.subTest(live=live, settings=settings),
                    patch.dict(os.environ, parent, clear=True),
                    patch("verify.shutil.which", return_value="node"),
                    patch.object(Path, "is_file", return_value=True),
                    patch("verify.subprocess.run") as run,
                ):
                    run.return_value.returncode = 1
                    with self.assertRaisesRegex(ValueError, "runner failed"):
                        verify.run(live)
                    env = run.call_args.kwargs["env"]
                    self.assertFalse(blocked.keys() & env.keys())
                    forwarded = {k: env[k] for k in settings if k in env}
                    self.assertEqual(forwarded, settings if live else {})

    def test_runner_isolates_credentials_and_checks_exit_status(self):
        def replay(args, *, cwd, env, **kwargs):
            self.assertEqual(args[2], "eval")
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("OPENAI_BASE_URL", env)
            self.assertEqual(
                json.loads((cwd / "suite.json").read_text()), verify.config(False)
            )
            (cwd / "report.json").write_text(
                json.dumps({"results": {"results": rows()}})
            )
            return unittest.mock.Mock(returncode=0)

        with (
            patch.dict(
                os.environ, {"OPENAI_API_KEY": "unused", "OPENAI_BASE_URL": "unused"}
            ),
            patch("verify.shutil.which", return_value="node"),
            patch.object(Path, "is_file", return_value=True),
            patch("verify.subprocess.run", side_effect=replay),
            self.assertRaisesRegex(ValueError, "status"),
        ):
            verify.run(False)


if __name__ == "__main__":
    unittest.main()
