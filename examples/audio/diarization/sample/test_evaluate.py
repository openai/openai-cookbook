"""Known-answer metric checks; no audio model or network calls."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

from evaluate import evaluate, load_run, normalized, render_report

ROOT = Path(__file__).resolve().parent


def segment(speaker, start, end, text="word"):
    return dict(speaker=speaker, start=start, end=end, text=text)


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.ref = json.loads((ROOT / "examples/reference.json").read_text())
        self.final = json.loads((ROOT / "examples/final.json").read_text())
        self.draft = json.loads((ROOT / "examples/draft.json").read_text())

    def test_known_errors_and_perfect_final(self):
        result = evaluate(self.ref, self.final, self.draft)
        d, f = result["metrics"]["draft"], result["metrics"]["final"]
        self.assertAlmostEqual(d["wer"]["rate"], 2 / 7)
        self.assertEqual(
            [d["wer"][k] for k in ("substitutions", "deletions", "insertions")],
            [2, 0, 0],
        )
        self.assertEqual(
            [
                d["der"][k]
                for k in ("miss_seconds", "false_alarm_seconds", "confusion_seconds")
            ],
            [0, 1, 2],
        )
        self.assertAlmostEqual(d["der"]["rate"], 0.6)
        self.assertEqual(f["wer"]["rate"], 0)
        self.assertEqual(f["der"]["rate"], 0)

    def test_arbitrary_label_permutation(self):
        for s in self.final["segments"]:
            s["speaker"] = {"S1": "other", "S2": "speaker-57"}[s["speaker"]]
        m = evaluate(self.ref, self.final)["metrics"]["final"]
        self.assertEqual(m["der"]["rate"], 0)
        self.assertEqual(m["speaker_mapping"], {"other": "A", "speaker-57": "B"})

    def test_wer_has_no_speaker_label_tiebreak(self):
        r = {
            "duration_seconds": 2,
            "segments": [segment("A", 0, 2, "hello"), segment("B", 0, 2, "world")],
        }
        h = {"segments": [segment("S2", 0, 2, "hello"), segment("S1", 0, 2, "world")]}
        self.assertEqual(evaluate(r, h)["metrics"]["final"]["wer"]["rate"], 0)

    def test_overlap_counts_each_speaker(self):
        r = {
            "duration_seconds": 3,
            "segments": [segment("A", 0, 2), segment("B", 1, 3)],
        }
        h = {"segments": [segment("S1", 0, 3)]}
        der = evaluate(r, h)["metrics"]["final"]["der"]
        self.assertEqual(der["reference_speaker_seconds"], 4)
        self.assertEqual(der["miss_seconds"], 1)
        self.assertEqual(der["confusion_seconds"], 1)
        self.assertEqual(der["rate"], 0.5)
        self.assertEqual(
            evaluate(r, h, skip_overlap=True)["metrics"]["final"]["der"][
                "reference_speaker_seconds"
            ],
            2,
        )

    def test_same_speaker_overlaps_are_unioned(self):
        r = {
            "duration_seconds": 3,
            "segments": [segment("A", 0, 2), segment("A", 1, 3)],
        }
        h = {"segments": [segment("S1", 0, 3)]}
        d = evaluate(r, h)["metrics"]["final"]["der"]
        self.assertEqual(d["reference_speaker_seconds"], 3)
        self.assertEqual(d["rate"], 0)

    def test_collar_is_per_side(self):
        r = {"duration_seconds": 4, "segments": [segment("A", 1, 3)]}
        h = {"segments": [segment("S1", 1.1, 3.1)]}
        self.assertAlmostEqual(evaluate(r, h)["metrics"]["final"]["der"]["rate"], 0.1)
        d = evaluate(r, h, collar=0.25)["metrics"]["final"]["der"]
        self.assertEqual(d["rate"], 0)
        self.assertAlmostEqual(d["reference_speaker_seconds"], 1.5)

    def test_both_der_graders_are_always_reported(self):
        r = {"duration_seconds": 4, "segments": [segment("A", 1, 3)]}
        h = {"segments": [segment("S1", 1.1, 3.1)]}
        result = evaluate(r, h, h, collar=0.5)
        for m in result["metrics"].values():
            self.assertAlmostEqual(m["der_exact"]["rate"], 0.1)
            self.assertEqual(m["der_exact"]["reference_speaker_seconds"], 2)
            self.assertEqual(m["der_250ms"]["rate"], 0)
            self.assertEqual(m["der_250ms"]["reference_speaker_seconds"], 1.5)
            self.assertEqual(m["der_250ms"]["collar_seconds_per_side"], 0.25)
            self.assertEqual(m["der"]["collar_seconds_per_side"], 0.5)

    def test_collar_can_remove_all_reference_speech(self):
        r = {"duration_seconds": 2, "segments": [segment("A", 1, 1.2)]}
        h = {"segments": [segment("S1", 1, 1.2)]}
        m = evaluate(r, h)["metrics"]["final"]
        self.assertEqual(m["der_exact"]["rate"], 0)
        self.assertIsNone(m["der_250ms"]["rate"])
        self.assertEqual(m["der_250ms"]["reference_speaker_seconds"], 0)

    def test_zero_denominators_and_empty_prediction(self):
        r = {"duration_seconds": 4, "segments": []}
        d = evaluate(r, {"segments": [segment("S1", 0, 1)]})["metrics"]["final"]
        self.assertIsNone(d["wer"]["rate"])
        self.assertEqual(d["wer"]["insertions"], 1)
        self.assertIsNone(d["der"]["rate"])
        self.assertEqual(d["der"]["false_alarm_seconds"], 1)
        d = evaluate(self.ref, {"segments": []})["metrics"]["final"]
        self.assertEqual(d["wer"]["rate"], 1)
        self.assertEqual(d["der"]["rate"], 1)

    def test_partial_requires_explicit_flag_and_keeps_denominator(self):
        self.final["status"] = "partial"
        self.final["segments"] = self.final["segments"][:1]
        with self.assertRaises(ValueError):
            evaluate(self.ref, self.final)
        r = evaluate(self.ref, self.final, allow_partial=True)
        self.assertEqual(r["metrics"]["final"]["der"]["reference_speaker_seconds"], 5)
        self.assertTrue(r["warnings"])

    def test_time_origin_and_invalid_spans_rejected(self):
        for value in (-1, float("nan"), True, 10):
            h = copy.deepcopy(self.final)
            h["segments"][0]["start"] = value
            with self.assertRaises(ValueError):
                evaluate(self.ref, h)
        self.final["duration_seconds"] = 240
        with self.assertRaises(ValueError):
            evaluate(self.ref, self.final)

    def test_normalization_preserves_fillers_and_repetitions(self):
        self.assertEqual(normalized("Um, I—I don’t know: 21."), "um i i dont know 21")

    def test_html_injection_is_escaped(self):
        self.final["segments"][0]["text"] = "</script><script>alert(1)</script>"
        output = render_report(evaluate(self.ref, self.final))
        self.assertNotIn("</script><script>alert", output)
        self.assertIn("\\u003c/script\\u003e", output)

    def test_report_preserves_template_markers_in_transcript(self):
        self.final["segments"][0]["text"] = "Read __AUDIO__ and __DATA__ literally."
        for audio in (False, True):
            with self.subTest(audio=audio):
                output = render_report(self.final, audio=audio)
                markup, _, script = output.partition(
                    '<script type="application/json" id="data">'
                )
                self.assertEqual(
                    json.loads(script.split("</script>", 1)[0]), self.final
                )
                self.assertEqual('<audio id="audio"' in markup, audio)

    def test_window_drafts_receive_recording_offsets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "transcript.json").write_text(
                json.dumps(
                    {
                        "status": "complete",
                        "segments": [],
                        "windows": [
                            {"window": 0, "start": 0},
                            {"window": 1, "start": 240},
                        ],
                    }
                )
            )
            for i in (0, 1):
                (root / f"window-{i:03d}").mkdir()
                (root / f"window-{i:03d}/draft.json").write_text(
                    json.dumps({"segments": [segment("S1", 0, 2)]})
                )
            _, draft = load_run(root)
            self.assertEqual([s["start"] for s in draft["segments"]], [0, 240])
            (root / "window-001/draft.json").unlink()
            self.assertEqual(load_run(root)[1]["status"], "partial")


if __name__ == "__main__":
    unittest.main()
