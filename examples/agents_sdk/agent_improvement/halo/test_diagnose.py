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
        self.assertFalse(any(s["name"] == "source.record" for s in self.records))
        with patch.object(diagnose, "diagnose") as paid, self.assertRaises(ValueError):
            diagnose.run(self.out, True)
        paid.assert_not_called()

    def test_missing_source_stops_paid_diagnosis(self):
        docs, notes = loop.inputs()
        rows, _, _ = loop.replay()
        spans = [loop.span(row["trace_id"], "sdk.function", {}) for row in rows]
        config = {"mode": "live", "manifest": list(docs)}
        out = self.out / "live"
        out.mkdir()
        loop.export(out, rows, config, spans, notes, docs)
        path = out / self.path.name
        self.assertEqual(diagnose.verify(path), config)
        spans.remove(next(s for s in spans if s["name"] == "source.record"))
        path.write_text("".join(json.dumps(s) + "\n" for s in spans), encoding="utf-8")
        with (
            patch.object(diagnose, "diagnose") as paid,
            self.assertRaisesRegex(ValueError, "Incomplete source records"),
        ):
            diagnose.run(out, True)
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

    def test_diagnosis_uses_exported_halo_model_or_legacy_model(self):
        for config, expected in [
            ({"models": {"agent": "analyst", "halo": "optimizer"}}, "optimizer"),
            ({"model": "original"}, "original"),
        ]:
            out = self.out / expected
            out.mkdir()
            with (
                patch.object(
                    diagnose, "verify", return_value={"mode": "live", **config}
                ),
                patch.object(
                    diagnose, "diagnose", return_value="Check sources."
                ) as paid,
            ):
                diagnose.run(out, True)
            paid.assert_called_once_with(out / self.path.name, expected)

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
