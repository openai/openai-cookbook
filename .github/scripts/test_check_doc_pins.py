import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import check_doc_pins as check


def fence(command):
    return f"~~~sh\n{command}\n~~~\n"


class TestPins(unittest.TestCase):
    def test_commands_and_literals(self):
        sample = fence(
            "# pip install unused==9.9\n"
            "uv pip install -U foo-bar==1.2 --torch-backend=auto\n"
            "./env/bin/pip3 install --quiet \\\n  'Foo_Bar[dev]==1.2' baz==3\n"
            "python -m pip install data==2.0rc1  # not-installed==1\n"
            "uv run --python 3.12 --with tool==4.5 tool check\n"
            "uv run --with=other==2.1 python -V"
        )
        self.assertEqual(
            check.pins(".md", sample),
            {
                ("foo-bar", "1.2"): 2,
                ("baz", "3"): 1,
                ("data", "2.0rc1"): 1,
                ("tool", "4.5"): 1,
                ("other", "2.1"): 1,
            },
        )

    def test_notebook_install_with_global_pip_options(self):
        for cmd in (
            "!pip -q",
            "%pip --quiet",
            "py -m pip",
            "python -I -m pip",
            "python -m pip --disable-pip-version-check",
            "pip --timeout 30 -vv",
        ):
            notebook = json.dumps(
                {"cells": [{"cell_type": "code", "source": f"{cmd} install demo==1"}]}
            )
            code, _, queries = self.run_scan(
                changed=True, posts={"examples/new.ipynb": notebook}
            )
            self.assertEqual((code, queries), (1, [("demo", "1")]))

    def test_pip_comments_and_paths_are_not_packages(self):
        sample = fence(
            "# pip install ignored==1 \\\n"
            "pip install demo==1 #don't deploy\n"
            "pip install --target dir==1 -r deps==2 more==2\n"
            "pip list --exclude fake==4"
        )
        self.assertEqual(
            check.pins(".md", sample), {("demo", "1"): 1, ("more", "2"): 1}
        )

    def test_quoted_hash_does_not_start_a_shell_comment(self):
        commands = fence(
            "pip install --target './Example #2' demo==1 # don't run this\n"
            'uv run --project "Notebook #1" --with demo==1 python\n'
            'pip install demo==1 --target "Optional #3"'
        )
        self.assertEqual(check.pins(".md", commands), {("demo", "1"): 3})

    def test_windows_lines_and_continuations(self):
        text = fence("pip install example-pkg==1.\\\n2").replace("\n", "\r\n")
        self.assertEqual(check.pins(".mdx", text), {("example-pkg", "1.2"): 1})

    def test_notebook_windows_sources_and_longer_fences(self):
        content = json.dumps(
            {
                "cells": [
                    {
                        "cell_type": "code",
                        "source": ["%pip install \\\r\n", " demo==1\r\n"],
                    },
                    {
                        "cell_type": "markdown",
                        "source": "~~~~sh\r\npip install more==2\r\n~~~~~\r\n",
                    },
                ]
            }
        )
        self.assertEqual(
            check.pins(".ipynb", content), {("demo", "1"): 1, ("more", "2"): 1}
        )

    def test_arguments_stop_at_comments_and_shell_separators(self):
        sample = fence(
            "pip install https://example.org/pkg.whl#sha256=000 demo==1; echo x==2\n"
            "uv  run\t--with foo==3 -w foo==3 python && echo --with other==7\n"
            "pip install 'bar==4; python_version < \"3.13\"' # comment==3\n"
            "\"baz==5; python_version < '3.12'\","
        )
        self.assertEqual(
            check.pins(".md", sample),
            {("demo", "1"): 1, ("foo", "3"): 2, ("bar", "4"): 1, ("baz", "5"): 1},
        )

    def test_inline_backticks_do_not_hide_the_next_fence(self):
        text = "````includes ``` code````\n" + fence("pip install demo==3")
        self.assertEqual(check.pins(".md", text), {("demo", "3"): 1})

    def test_indented_literal_does_not_hide_a_later_install(self):
        text = "    ~~~\n\n```python\n%pip install demo==3\n```"
        notebook = json.dumps({"cells": [{"cell_type": "markdown", "source": text}]})
        for suffix, source in ((".md", text), (".mdx", text), (".ipynb", notebook)):
            with self.subTest(suffix=suffix):
                self.assertEqual(check.pins(suffix, source), {("demo", "3"): 1})

    def test_list_fences_are_relative_to_the_list_item(self):
        text = (
            "12. Run this command.\n\n"
            "     ~~~sh\n    pip install first==1\n    ~~~\n"
            "\n" + fence("pip install second==2")
        )
        self.assertEqual(
            check.pins(".md", text), {("first", "1"): 1, ("second", "2"): 1}
        )

    def test_list_content_can_start_on_the_next_line_or_wrap(self):
        for prefix in (
            "1.\n",
            "-   \n",
            "1. Install\nthese packages.\n\n",
            "-     code\n\n",
        ):
            with self.subTest(prefix=prefix):
                text = prefix + "    ~~~sh\n    pip install demo==3\n    ~~~\n"
                self.assertEqual(check.pins(".md", text), {("demo", "3"): 1})

    def test_empty_or_ended_list_does_not_capture_an_indented_literal(self):
        for prefix in (
            "1.\n\n",
            "- Item\n\nOutside\n\n",
            "- Item\n# Header\n\n",
            "- - -\n\n",
        ):
            with self.subTest(prefix=prefix):
                text = prefix + "    ~~~\n    pip install ignored==1\n    ~~~\n\n"
                text += "```sh\npip install demo==3\n```"
                self.assertEqual(check.pins(".md", text), {("demo", "3"): 1})

    def test_leaving_a_list_does_not_swallow_the_next_fence(self):
        text = "- Example\n  - ```text\n    unfinished\n\n" + fence(
            "pip install demo==3"
        )
        self.assertEqual(check.pins(".md", text), {("demo", "3"): 1})

    def test_notebook_uses_sources_only(self):
        content = json.dumps(
            {
                "cells": [
                    {
                        "cell_type": "code",
                        "source": [
                            "%pip install widgets==2.3\n",
                            "!pip install abc==4.1\n",
                            "raise SystemExit()",
                        ],
                        "outputs": [{"text": "pip install output==1.0"}],
                    },
                    {
                        "cell_type": "markdown",
                        "source": [fence("pip install from-text==1.2")],
                    },
                    {
                        "cell_type": "code",
                        "source": ["deps = [\n", '    "demo[part]==0.8",\n', "]\n"],
                    },
                    {"cell_type": "raw", "source": ["pip install raw==1"]},
                ]
            }
        )
        self.assertEqual(
            check.pins(".ipynb", content),
            {
                ("widgets", "2.3"): 1,
                ("abc", "4.1"): 1,
                ("from-text", "1.2"): 1,
                ("demo", "0.8"): 1,
            },
        )

    def test_ignore_prose_unpinned_and_direct_references(self):
        s = "pip install prose==1.0\n" + fence(
            "if n==1: pass\n"
            "print('pip install example==4')\n"
            "pip install foo==1.* bar>=5 tox -r req.txt https://example.com/a==5\n"
            "pip install thing@https://example.com/a==2\n"
            "# pip install unused==1.1"
        )
        self.assertFalse(check.pins(".mdx", s))

    def fetch(self, payload, status=200):
        with patch.object(check, "build_opener") as opener:
            request = opener.return_value.open
            response = request.return_value.__enter__.return_value
            response.status = status
            response.read.return_value = json.dumps(payload).encode()
            got = check.release_advisories("tools-pkg", "1.0")
            opener.assert_called_once_with(check.NoRedirect)
            request.assert_called_once_with(
                "https://pypi.org/pypi/tools-pkg/1.0/json", timeout=10
            )
            return got

    def test_redirects_are_refused(self):
        handler = check.NoRedirect()
        for code in (301, 302, 303, 307, 308):
            self.assertIsNone(
                handler.redirect_request(
                    None, None, code, "", {}, "https://example.org/"
                )
            )

    def test_release_results(self):
        pkg = {"info": {"name": "Tools_Pkg", "version": "1.0.0"}, "vulnerabilities": []}
        self.assertEqual(check.advisory_status(self.fetch(pkg)), (False, False))
        pkg["vulnerabilities"].append(
            {"withdrawn": "2025-01-01T02:00:00Z", "id": "OLD"}
        )
        self.assertEqual(check.advisory_status(self.fetch(pkg)), (False, False))
        pkg["vulnerabilities"].append({"withdrawn": None, "id": "CURRENT"})
        self.assertEqual(check.advisory_status(self.fetch(pkg)), (True, False))
        for bad in [
            {},
            dict(pkg, info={"name": None, "version": "1.0"}),
            dict(pkg, info={"name": "tools-pkg", "version": "2.0"}),
            dict(pkg, vulnerabilities={}),
        ]:
            with self.assertRaises((ValueError, KeyError)):
                self.fetch(bad)
        with self.assertRaises(ValueError):
            self.fetch(pkg, status=302)

    def run_scan(
        self, changed=False, report=False, lookup=None, posts=None, prior=None
    ):
        before = prior or {"examples/demo.md": fence("pip install old==1.2 same==1.0")}
        after = posts or {
            "examples/demo.md": fence("pip install old==1.2 same==1.1"),
            "articles/hello.md": fence("uv pip install same==1.1"),
        }

        def git(*args):
            if args[0] == "ls-tree":
                return b"".join(
                    k.encode() + b"\0" for k in (after if "HEAD" in args else before)
                )
            if args[0] == "diff":
                return b"\0".join(k.encode() for k in after) + b"\0"
            ref, name = args[-1].split(":", 1)
            return (after if ref == "HEAD" else before)[name].encode()

        with (
            patch.object(check, "git", git),
            patch.object(
                check,
                "release_advisories",
                side_effect=lookup or (lambda *a: [{"withdrawn": None}]),
            ) as f,
        ):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(out):
                rc = check.scan(changed, report)
        return rc, out.getvalue(), [call.args for call in f.call_args_list]

    def test_only_new_pins_and_no_ci_details(self):
        code, out, queries = self.run_scan(changed=True)
        self.assertEqual((code, queries), (1, [("same", "1.1")]))
        self.assertNotIn("same", out)
        self.assertNotIn("demo.md", out)
        self.assertEqual(
            self.run_scan(
                changed=True, posts={"examples/demo.md": fence("pip install old==1.2")}
            )[2],
            [],
        )

    def test_repeated_pin_checks_the_new_occurrences_once(self):
        doc = fence(
            "pip install old==1.2 same==1.0\npip install old==1.2\npip install old==1.2"
        )
        code, _, queries = self.run_scan(changed=True, posts={"examples/demo.md": doc})
        self.assertEqual((code, queries), (1, [("old", "1.2")]))

    def test_uv_program_argument_does_not_mask_a_new_install(self):
        for program in ("-- python app.py", "python app.py", "script.py"):
            for option in ("--with sample==1.0", "--with=sample==1.0", "-wsample==1.0"):
                prefix = "uv run --no-env-file --project demo -p 3.14"
                prior = {"examples/demo.md": fence(f"{prefix} {program} {option}")}
                posts = {"examples/demo.md": fence(f"{prefix} {option} {program}")}
                code, _, queries = self.run_scan(changed=True, prior=prior, posts=posts)
                self.assertEqual((code, queries), (1, [("sample", "1.0")]))

    def test_changed_healthy_pin_passes_and_unavailable_data_fails(self):
        self.assertEqual(self.run_scan(changed=True, lookup=lambda *a: [])[0], 0)
        code, out, _ = self.run_scan(changed=True, lookup=TimeoutError("private"))
        self.assertEqual(code, 2)
        self.assertNotIn("private", out)
        self.assertNotIn("demo.md", out)

    def test_untrusted_input_has_a_request_budget(self):
        doc = fence("pip install " + " ".join(f"sample-{i}==2.3" for i in range(51)))
        code, _, queries = self.run_scan(changed=True, posts={"examples/demo.md": doc})
        self.assertEqual((code, queries), (2, []))

    def test_invalid_advisories_do_not_hide_matches_in_the_same_release(self):
        active = {"withdrawn": None}
        for bad in [{}, None, {"withdrawn": " "}, {"withdrawn": "not-a-date"}]:
            for records in [[active, bad], [bad, active]]:
                code, out, _ = self.run_scan(
                    report=True, lookup=lambda *args, entries=records: entries
                )
                self.assertEqual(code, 2)
                self.assertIn("::warning::", out)
                self.assertNotIn("demo.md", out)

    def test_reports_do_not_hide_matches_when_a_check_fails(self):
        def response(name, version):
            if name == "old":
                raise OSError("server diagnostic")
            return [{"withdrawn": None}]

        for report in (False, True):
            code, out, queries = self.run_scan(report=report, lookup=response)
            self.assertEqual((code, len(queries)), (2, 2))
            self.assertNotIn("server diagnostic", out)
            self.assertIn("::warning::" if report else "same==1.1", out)
        code, out, _ = self.run_scan(report=True)
        self.assertEqual(code, 0)
        self.assertIn("::warning::", out)
        self.assertNotIn("same", out)
        self.assertNotIn("hello.md", out)
