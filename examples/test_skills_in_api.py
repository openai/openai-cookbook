# /// script
# requires-python = ">=3.14"
# dependencies = ["openai==3.76.1", "pandas==3.1.2"]
# ///

"""Run the actual CSV script and check the hosted flow without an API key."""

import io
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from csv_insights_skill import demo, run  # noqa: E402


class CsvSkillTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "out"

    def run_skill(self, data):
        path = self.root / "input.csv"
        path.write_bytes(data)
        run.main(["--input", str(path), "--outdir", str(self.output)])

    def read_summary(self):
        report = (self.output / "report.md").read_text(encoding="utf-8")
        table = report.split("```text\n")[1].split("```")[0]
        return pd.read_csv(io.StringIO(table), sep=r"\s+", index_col=0)

    def test_bundled_input(self):
        self.run_skill((demo.ROOT / "assets/example.csv").read_bytes())
        report = (self.output / "report.md").read_text(encoding="utf-8")
        for line in ("**Rows:** 3", "**Columns:** 3", "- `quantity`: 1", "mean"):
            self.assertIn(line, report)
        self.assertEqual(
            (self.output / "histogram.txt").read_bytes().splitlines(),
            [b"quantity", b"2 | # (1)", b"3 | # (1)"],
        )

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
        self.assertFalse((self.output / "histogram.txt").exists())

    def test_uses_next_numeric_column_when_first_is_empty(self):
        self.run_skill(b"quantity,price\n,12\n,15\n")
        self.assertTrue((self.output / "histogram.txt").is_file())

    def test_histogram_skips_infinite_values_and_columns(self):
        self.run_skill(b"quantity,price\ninf,12\n-inf,inf\n,18\n")
        report = (self.output / "report.md").read_text(encoding="utf-8")
        self.assertIn("Infinite values are excluded", report)
        self.assertIn("- `quantity`: 1", report)
        self.assertNotIn("- `price`:", report)
        summary = self.read_summary()
        self.assertEqual(summary.loc["count", "quantity"], 0)
        self.assertEqual(summary.loc["count", "price"], 2)
        self.assertEqual(summary.loc["mean", "price"], 15)
        self.assertEqual(
            (self.output / "histogram.txt").read_text().splitlines(),
            ["price", "12 | # (1)", "18 | # (1)"],
        )

    def test_histogram_keeps_first_column_with_finite_values(self):
        self.run_skill(b"quantity,price\n0,12\n-inf,inf\n4,18\n")
        self.assertEqual(
            (self.output / "histogram.txt").read_text().splitlines(),
            ["quantity", "0 | # (1)", "4 | # (1)"],
        )

    def test_no_histogram_without_finite_values(self):
        self.run_skill(b"quantity,category\ninf,books\n-inf,games\n")
        self.assertTrue((self.output / "report.md").is_file())
        self.assertFalse((self.output / "histogram.txt").exists())

    def test_groups_more_than_ten_values(self):
        rows = b"".join(f"{i}\n".encode() for i in range(11))
        self.run_skill(b"quantity\ninf\n-inf\n" + rows)
        lines = (self.output / "histogram.txt").read_text().splitlines()
        self.assertEqual(len(lines), 11)
        self.assertEqual(
            sum(int(line.rsplit("(", 1)[1][:-1]) for line in lines[1:]), 11
        )

    def test_bins_adjacent_timestamps_after_infinite_column(self):
        start = 10**18
        rows = "".join(f"inf,{start + i}\n" for i in range(11))
        self.run_skill(f"quantity,ts_ns\n{rows}".encode())
        lines = (self.output / "histogram.txt").read_text().splitlines()
        self.assertEqual(lines[0], "ts_ns")
        self.assertEqual(lines[1], f"[{start}, {start + 1}] | ## (2)")
        self.assertEqual(
            lines[2:],
            [f"[{n}, {n}] | # (1)" for n in range(start + 2, start + 11)],
        )
        self.assertAlmostEqual(
            self.read_summary().loc["std", "ts_ns"], 11**0.5, places=6
        )

    def test_bins_across_signed_integer_limits(self):
        minimum = -(2**63)
        maximum = 2**63 - 1
        values = [minimum, *range(-4, 5), maximum]
        self.run_skill(("x\n" + "".join(f"{n}\n" for n in values)).encode())
        lines = (self.output / "histogram.txt").read_text().splitlines()
        self.assertEqual(
            [int(line.rsplit("(", 1)[1][:-1]) for line in lines[1:]],
            [1, 0, 0, 0, 4, 5, 0, 0, 0, 1],
        )
        self.assertAlmostEqual(self.read_summary().loc["mean", "x"], -1 / 11, places=6)

    def test_keeps_ten_large_integers_exact(self):
        values = range(2**64 - 10, 2**64)
        self.run_skill(("id\n" + "".join(f"{n}\n" for n in values)).encode())
        self.assertEqual(
            (self.output / "histogram.txt").read_text().splitlines(),
            ["id", *(f"{n} | # (1)" for n in values)],
        )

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
            patch.object(demo, "OpenAI") as client,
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
            "histogram.txt": b"quantity\n2 | # (1)\n3 | # (1)\n",
        }
        client.containers.files.list.return_value = [
            SimpleNamespace(id=name, path=f"{demo.OUTPUT}/{name}", bytes=None)
            for name, data in self.data.items()
        ]

        def retrieve(name, **kwargs):
            return nullcontext(
                SimpleNamespace(iter_bytes=lambda chunk_size: [self.data[name]])
            )

        client.containers.files.content.with_streaming_response.retrieve.side_effect = (
            retrieve
        )

    def test_version_retry_mount_and_cleanup(self):
        client = self.client
        lookup = client.skills.versions.retrieve
        lookup.side_effect = [FileNotFoundError(), lookup.return_value]
        with (
            patch.object(demo, "NotFoundError", FileNotFoundError),
            patch.object(demo.time, "sleep"),
        ):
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
            ("histogram.txt", b"quantity\n2 | # (1)\n3 | # (2)"),
            ("report.md", b"x" * 65537),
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


if __name__ == "__main__":
    unittest.main()
