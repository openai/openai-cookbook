"""Read a real export in the separate HALO environment without making requests."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import diagnose

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import loop  # noqa: E402


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "run"
        loop.run(self.out)
        self.path = self.out / "halo_optimization_context.jsonl"
        self.records = [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
        ]

    def test_index_and_prevent_paid_replay(self):
        self.assertEqual(diagnose.verify(self.path)["mode"], "saved")
        with patch.object(diagnose, "diagnose") as paid, self.assertRaises(ValueError):
            diagnose.run(self.out, True)
        paid.assert_not_called()

    def test_reject_duplicate_dropped_and_mismatched(self):
        rows = self.records
        for invalid in [
            rows[:-1],
            rows + [rows[0]],
            [rows[1], *rows[1:]],
            [dict(rows[0], trace_id="wrong"), *rows[1:]],
        ]:
            self.path.write_text(
                "".join(json.dumps(r) + "\n" for r in invalid), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                diagnose.verify(self.path)

    def test_only_final_report_reaches_handoff(self):
        events = [
            SimpleNamespace(final=False, item=None),
            SimpleNamespace(
                final=True, item=SimpleNamespace(content="Check the memo.")
            ),
        ]
        with (
            patch("engine.main.run_engine", return_value=events) as engine,
            patch("agents.set_trace_processors"),
        ):
            self.assertEqual(
                diagnose.diagnose(self.path, "example-model"), "Check the memo."
            )
            self.assertEqual(engine.call_args.args[2], self.path)
            engine.return_value = []
            with self.assertRaises(ValueError):
                diagnose.diagnose(self.path, "example-model")
