"""Run the actual CSV script and check the hosted flow without an API key."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

import demo
import run


class CsvSkillTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "out"

    def run_skill(self, data):
        path = self.root / "input.csv"
        path.write_bytes(data)
        run.main(["--input", str(path), "--outdir", str(self.output)])

    def test_bundled_input(self):
        self.run_skill((demo.ROOT / "assets/example.csv").read_bytes())
        report = (self.output / "report.md").read_text(encoding="utf-8")
        for line in ("**Rows:** 3", "**Columns:** 3", "- `quantity`: 1", "mean"):
            self.assertIn(line, report)
        self.assertTrue((self.output / "plot.png").read_bytes().startswith(b"\x89PNG"))

    def test_refuses_stale_output(self):
        self.output.mkdir()
        stale = self.output / "report.md"
        stale.write_bytes(b"previous")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.run_skill(demo.SAMPLE)
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(stale.read_bytes(), b"previous")

    def test_empty_numeric_column_has_no_histogram(self):
        self.run_skill(b"quantity,category\n,books\n,games\n")
        self.assertTrue((self.output / "report.md").exists())
        self.assertFalse((self.output / "plot.png").exists())

    def test_uses_next_numeric_column_when_first_is_empty(self):
        self.run_skill(b"quantity,price\n,12\n,15\n")
        self.assertTrue((self.output / "plot.png").is_file())

    def test_exact_bundle(self):
        with ZipFile(io.BytesIO(demo.bundle(demo.ROOT))) as archive:
            self.assertEqual(
                archive.namelist(),
                [
                    "csv-insights/SKILL.md",
                    "csv-insights/run.py",
                    "csv-insights/assets/example.csv",
                ],
            )

    def test_rejects_replacement_data_and_links(self):
        for name in demo.FILES:
            target = self.root / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(b"private")
        with self.assertRaisesRegex(ValueError, "synthetic"):
            demo.bundle(self.root)
        script = self.root / "run.py"
        script.unlink()
        script.symlink_to(demo.ROOT / "run.py")
        with self.assertRaisesRegex(ValueError, "regular"):
            demo.bundle(self.root)

    def test_only_explicit_live_flag_can_create_a_client(self):
        with (
            patch("demo.OpenAI") as client,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            demo.main([])
            with self.assertRaises(SystemExit):
                demo.main(["--l"])
            with (
                patch.dict("os.environ", {}, clear=True),
                self.assertRaises(SystemExit),
            ):
                demo.main(["--live"])
            client.assert_not_called()


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.client = client = Mock()
        client.skills.create.return_value = SimpleNamespace(
            id="sk1", default_version="2"
        )
        client.skills.versions.retrieve.return_value = SimpleNamespace(version="2")
        client.containers.create.return_value = SimpleNamespace(id="ct1")
        client.responses.create.return_value = SimpleNamespace(
            status="completed", output=[SimpleNamespace(type="shell_call")]
        )
        self.data = {
            "report.md": b"**Rows:** 3  \n**Columns:** 3\n- `quantity`: 1",
            "plot.png": b"\x89PNG\r\n\x1a\nexample",
        }
        client.containers.files.list.return_value = [
            SimpleNamespace(id=name, path=f"{demo.OUTPUT}/{name}", bytes=len(data))
            for name, data in self.data.items()
        ]
        client.containers.files.content.retrieve.side_effect = lambda name, **kwargs: (
            SimpleNamespace(content=self.data[name])
        )

    def test_version_retry_mount_and_cleanup(self):
        client = self.client
        lookup = client.skills.versions.retrieve
        lookup.side_effect = [FileNotFoundError(), lookup.return_value]
        with patch("demo.NotFoundError", FileNotFoundError), patch("demo.time.sleep"):
            demo.hosted(client, b"zip")
        self.assertEqual(lookup.call_args_list, [call("2", skill_id="sk1")] * 2)
        opts = client.containers.create.call_args.kwargs
        self.assertEqual(opts["network_policy"], {"type": "disabled"})
        self.assertEqual(
            opts["skills"],
            [{"type": "skill_reference", "skill_id": "sk1", "version": "2"}],
        )
        request = client.responses.create.call_args.kwargs
        self.assertFalse(request["store"])
        self.assertEqual(request["tools"][0]["environment"]["container_id"], "ct1")
        self.assertEqual(
            client.mock_calls[-2:],
            [call.containers.delete("ct1"), call.skills.delete("sk1")],
        )

    def test_container_failure_removes_skill(self):
        self.client.containers.create.side_effect = ValueError
        with self.assertRaises(ValueError):
            demo.hosted(self.client, b"zip")
        self.client.containers.delete.assert_not_called()
        self.client.skills.delete.assert_called_once_with("sk1")

    def test_incomplete_response_still_cleans_up(self):
        self.client.responses.create.return_value.status = "incomplete"
        with self.assertRaisesRegex(ValueError, "completed"):
            demo.hosted(self.client, b"zip")
        self.client.containers.delete.assert_called_once_with("ct1")
        self.client.skills.delete.assert_called_once_with("sk1")

    def test_bad_artifacts_fail(self):
        for name, data in [
            ("report.md", b"**Rows:** 30\n**Columns:** 3\n- `quantity`: 1"),
            ("plot.png", b"bad"),
        ]:
            with (
                self.subTest(name=name),
                patch.dict(self.data, {name: data}),
                self.assertRaisesRegex(ValueError, name),
            ):
                demo.hosted(self.client, b"zip")

    def test_both_deletes_attempted_if_one_fails(self):
        self.client.containers.delete.side_effect = OSError("private details")
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(OSError):
            demo.hosted(self.client, b"zip")
        self.client.skills.delete.assert_called_once_with("sk1")
        self.assertIn("ct1", errors.getvalue())
        self.assertNotIn("private", errors.getvalue())
