import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import check_inline_dependencies as check


def script(*deps):
    return (
        '# /// script\n# requires-python = ">=3.11"\n'
        f"# dependencies = {json.dumps(deps)}\n# ///\n"
        "raise RuntimeError('do not run me')\n"
    ).encode()


def result(code=0, findings=(), count=1):
    report = {
        "summary": {
            "audited_packages": count,
            "vulnerabilities": len(findings),
            "adverse_statuses": 0,
        },
        "vulnerabilities": [
            {"dependency": {"name": package}, "id": advisory}
            for package, advisory in findings
        ],
        "adverse_statuses": [],
    }
    return subprocess.CompletedProcess([], code, json.dumps(report))


class InlineTests(unittest.TestCase):
    def setUp(self):
        check.audit.cache_clear()
        self.addCleanup(check.audit.cache_clear)

    def test_read_script_without_executing_it(self):
        data = b"\xef\xbb\xbf" + script("z>=1", "a[b]").replace(b"\n", b"\r\n")
        self.assertEqual(check.requirements(data), ("a[b]", "z>=1"))
        self.assertEqual(check.requirements(b"print('hello')"), ())
        self.assertEqual(check.requirements(script()), ())

    def test_unsupported_or_invalid_headers(self):
        for data in [
            script("foo @ file:///tmp/local"),
            script("foo @ https://example.org/pkg.whl"),
            script("foo; os_name == 'posix'"),
            script(4),
            script("--index-url evil"),
            script() * 2,
            script().replace(b"# ///\n", b""),
            script().replace(b">=3.11", b"<3.12"),
            script().replace(b"# ///\n", b"# [tool.uv]\n# ///\n"),
            script().replace(b"[]", b'"foo"'),
            b"# /// script\nimport os\n# ///\n",
        ]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                check.requirements(data)

    def test_only_metadata_reaches_resolver(self):
        def resolve(command, *, cwd, env, **kwargs):
            self.assertTrue(Path(command[0]).is_absolute())
            self.assertEqual([Path(command[0]).stem, command[1]], ["uv", "audit"])
            for flag in (
                "--no-build",
                "--no-config",
                "--no-sources",
                "--no-python-downloads",
            ):
                self.assertIn(flag, command)
            self.assertNotIn("OPENAI_API_KEY", env)
            data = (Path(cwd) / command[command.index("--script") + 1]).read_bytes()
            self.assertNotIn(b"RuntimeError", data)
            self.assertEqual(check.requirements(data), ("a",))
            return result(1, [("transitive_Dep", "test-1")])

        with (
            patch.dict("os.environ", {"OPENAI_API_KEY": "unused-fixture"}),
            patch.object(subprocess, "run", side_effect=resolve) as run,
        ):
            for _ in range(2):
                self.assertEqual(
                    check.audit(check.requirements(script("a"))),
                    {("transitive-dep", "test-1")},
                )
            run.assert_called_once()

    def test_incomplete_output_is_not_a_clean_result(self):
        for response in [
            result(2),
            result(1),
            result(count=0),
            result(0, [("dep", "test-1")]),
            subprocess.CompletedProcess([], 1, ""),
        ]:
            with (
                patch.object(subprocess, "run", return_value=response),
                self.assertRaises(ValueError),
            ):
                check.audit(("a",))

    def test_partial_resolution_or_adverse_status_requires_review(self):
        with (
            patch.object(subprocess, "run", return_value=result(count=1)),
            self.assertRaisesRegex(check.AuditError, "incomplete"),
        ):
            check.audit(("a", "b"))
        flagged = result()
        report = json.loads(flagged.stdout)
        report["adverse_statuses"] = [{"name": "private-name"}]
        flagged.stdout = json.dumps(report)
        with (
            patch.object(subprocess, "run", return_value=flagged),
            self.assertRaisesRegex(check.AuditError, "^package status needs review$"),
        ):
            check.audit(("a",))

    def test_project_locks_include_dev_and_transitive_packages(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            lock = folder / "uv.lock"
            lock.write_text(
                'package = [{ name="sample", source={ virtual="." } },'
                '{ name="direct", version="1", source={ registry="https://pypi.org" } },'
                '{ name="dev-only", version="2", source={ registry="https://pypi.org" } }]'
            )
            (folder / "pyproject.toml").touch()
            output = io.StringIO()
            affected = result(1, [("dev-only", "private-id")], count=2)
            with (
                patch.object(check, "git", return_value=str(lock).encode() + b"\0"),
                patch.object(subprocess, "run", return_value=affected) as run,
                redirect_stdout(output),
            ):
                self.assertEqual(check.scan_locks(report=True), 0)
                self.assertIn("::warning::", output.getvalue())
                self.assertNotIn("private-id", output.getvalue())
                self.assertNotIn(tmp, output.getvalue())
                self.assertEqual(run.call_args.kwargs["cwd"], folder)
                args = run.call_args.args[0]
                self.assertIn("--locked", args)
                self.assertIn("--no-build", args)
                self.assertNotIn("--no-dev", args)
                self.assertEqual(check.scan_locks(), 1)
                self.assertIn("private-id", output.getvalue())
                run.return_value = result(count=1)
                self.assertEqual(check.scan_locks(report=True), 2)
                run.return_value = result(count=2)
                self.assertEqual(check.scan_locks(report=True), 0)
                lock.rename(folder / "target")
                lock.symlink_to(folder / "target")
                self.assertEqual(check.scan_locks(report=True), 2)
                self.assertEqual(run.call_count, 4)

    def test_no_project_locks_is_incomplete(self):
        with (
            patch.object(check, "git", return_value=b""),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(check.scan_locks(report=True), 2)

    def compare(self, before, current, audit, changed=True, report=False):
        name = b"examples/sub/##[warning]space name.py"

        def git(*args):
            if args[0] == "ls-tree" and "HEAD^1" in args and before is None:
                return b""
            if args[0] in {"ls-tree", "diff"}:
                return name + b"\0"
            self.assertEqual(args[:2], ("cat-file", "blob"))
            return before if args[-1].startswith("HEAD^1:") else current

        output = io.StringIO()
        with (
            patch.object(check, "git", git),
            patch.object(check, "audit", side_effect=audit),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            return check.scan(changed, report=report), output.getvalue()

    def test_report_checks_unchanged_scripts_without_printing_details(self):
        data = script("example==1")
        for findings, status, count in [
            (set(), 0, 0),
            ({("private-dep", "private-a"), ("private-dep", "private-b")}, 0, 2),
            (subprocess.TimeoutExpired("uv", 90), 2, None),
        ]:
            with self.subTest(status=status, count=count):
                code, output = self.compare(
                    data, data, [findings], changed=False, report=True
                )
                self.assertEqual(code, status)
                self.assertEqual("::warning::" in output, bool(count))
                self.assertNotIn("private-", output)
                self.assertNotIn("space name.py", output)
                if status == 0:
                    self.assertIn("Audited 1 scripts", output)
                    self.assertIn(f"Found {count} total", output)

    def test_discovery_failure_is_incomplete_and_omits_tool_output(self):
        for changed, report in [(False, True), (False, False), (True, False)]:
            error = subprocess.CalledProcessError(128, "private-command")
            output = io.StringIO()
            with (
                self.subTest(changed=changed, report=report),
                patch.object(check, "git", side_effect=error),
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                self.assertEqual(check.scan(changed, report=report), 2)
                self.assertIn("Could not list", output.getvalue())
                self.assertNotIn("private-", output.getvalue())

    def test_parser_recursion_limit_does_not_skip_later_scripts(self):
        paths = {"examples/a.py", "examples/b.py"}
        with (
            patch.object(check, "tracked", return_value=paths),
            patch.object(check, "git", return_value=script("dep")),
            patch.object(
                check, "requirements", side_effect=[RecursionError(), ("dep",)]
            ),
            patch.object(check, "audit", return_value=set()) as audit,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(check.scan(False, report=True), 2)
            audit.assert_called_once_with(("dep",))

    def test_full_scans_keep_matches_before_and_after_a_failure(self):
        findings = [
            {("private-one", "private-id-1")},
            subprocess.TimeoutExpired("uv", 90),
            {("private-two", "private-id-2")},
        ]
        paths = {f"examples/private-{i}.py" for i in range(3)}
        for report in (False, True):
            output = io.StringIO()
            with (
                self.subTest(report=report),
                patch.object(check, "tracked", return_value=paths),
                patch.object(
                    check, "git", side_effect=[script(f"lib{i}") for i in range(3)]
                ),
                patch.object(check, "audit", side_effect=findings),
                redirect_stdout(output),
                redirect_stderr(output),
            ):
                self.assertEqual(check.scan(False, report=report), 2)
                text = output.getvalue()
                self.assertIn("Incomplete audit. 2 checked, 1 failed.", text)
                self.assertIn("2 confirmed advisory matches", text)
                if report:
                    self.assertEqual(text.count("::warning::"), 1)
                    self.assertNotIn("private-", text)
                else:
                    self.assertIn("private-one private-id-1", text)
                    self.assertIn('Could not audit "examples/private-1.py"', text)
                    self.assertIn("private-two private-id-2", text)
                    self.assertNotIn("::warning::", text)

    def test_full_scans_flush_matches_before_a_later_resolver_stalls(self):
        for report in (False, True):
            with self.subTest(report=report):
                self.check_buffered_output(report)

    def check_buffered_output(self, report):
        buffered = io.BytesIO()

        def resolve(dependencies):
            if dependencies == ("first",):
                return {("private-dep", "private-id")}
            # Only flushed bytes would survive if a stuck process were terminated.
            visible = buffered.getvalue()
            if report:
                self.assertIn(b"::warning::Found 1 advisory match so far.", visible)
                self.assertNotIn(b"private-", visible)
            else:
                self.assertIn(b"private-dep private-id", visible)
            raise subprocess.TimeoutExpired("uv", 90)

        with (
            io.TextIOWrapper(buffered, encoding="utf-8") as output,
            patch.object(
                check, "tracked", return_value={"private-a.py", "private-b.py"}
            ),
            patch.object(check, "git", side_effect=[script("first"), script("next")]),
            patch.object(check, "audit", side_effect=resolve),
            redirect_stdout(output),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(check.scan(False, report=report), 2)

    def test_changed_stops_at_the_first_error(self):
        paths = {"examples/a.py", "examples/b.py"}
        with (
            patch.object(check, "tracked", side_effect=[paths, set()]),
            patch.object(
                check,
                "git",
                side_effect=[b"examples/a.py\0examples/b.py\0", script("a")],
            ),
            patch.object(
                check, "audit", side_effect=check.AuditError("unresolved")
            ) as run,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(check.scan(True), 2)
            run.assert_called_once_with(("a",))

    def test_base_comparison(self):
        old, new = script("a==1"), script("a==2")
        status, output = self.compare(None, script("foo @ file:///secret-name"), [])
        self.assertEqual(status, 2)
        self.assertNotIn("##[", output)
        self.assertIn("manual review", output)
        self.assertNotIn("secret-name", output)
        existing = {("lib", "test-1")}
        extra = existing | {("lib", "test-2")}
        self.assertEqual(self.compare(old, old + b"# edit\n", [])[0], 0)
        self.assertEqual(self.compare(old, new, [existing, existing])[0], 0)
        self.assertEqual(self.compare(old, new, [set()])[0], 0)
        self.assertEqual(self.compare(old, new, [extra, existing])[0], 1)
        status, output = self.compare(None, new, [existing])
        self.assertEqual(status, 1)
        self.assertIn("space name.py", output)
        self.assertNotIn("##[", output)
        self.assertNotIn("test-1", output)
        self.assertIn("test-1", self.compare(None, new, [existing], changed=False)[1])
        self.assertEqual(
            self.compare(None, new, [subprocess.TimeoutExpired("uv", 90)])[0], 2
        )
