"""Read the actual included recordings and reject incomplete or mismatched audio."""
import hashlib
import html
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recorded_audio import inspect_pcm, read_listening_set

EXAMPLE = Path(__file__).resolve().parents[1]


class RecordedAudioTests(unittest.TestCase):
    def test_truncated_fixed_length_recording_fails_even_without_a_reference_hash(self):
        raw = (EXAMPLE / "fixtures/audio/lakshmi-before.wav").read_bytes()
        with self.assertRaisesRegex(ValueError, "Truncated"):
            inspect_pcm(io.BytesIO(raw[:-8]))


class ListeningSetTests(unittest.TestCase):
    def setUp(self):
        fixtures = EXAMPLE / "fixtures"
        self.manifest_path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "manifest.json"
        self.manifest = json.loads((fixtures / "arabic_assistant_pair.json").read_text(encoding="utf-8"))
        self.group = self.manifest["assessments"][0]
        for clip in self.manifest["clips"]:
            clip["file"] = str(fixtures / clip["file"])
        self.group["source_file"] = str(fixtures / self.group["source_file"])

    def replay(self):
        self.manifest_path.write_text(json.dumps(self.manifest))
        return read_listening_set(self.manifest_path)

    def test_recorded_assistant_pair(self):
        _, clips = self.replay()
        self.assertEqual(list(clips), self.group["clip_ids"])
        self.assertEqual(clips["dialect-pressure"]["duration_seconds"], 28.62)
        self.assertEqual(self.group["scores"]["Khaleeji pronunciation"], 4)

    def test_packaged_scores_and_clip_assignments_must_match_source(self):
        original = self.group.copy()
        for change in ({"scores": {**self.group["scores"], "Naturalness": 5}}, {"source_entry": "missing"},
                       {"id": "other voice"}, {"clip_ids": ["dialect-pressure", "recommendation"]},
                       {"scale_max": 10}, {"scope": "voice-level"}):
            with self.subTest(change=change):
                self.group.update(change)
                with self.assertRaisesRegex(ValueError, "source entry"):
                    self.replay()
                self.group.update(original)

    def test_roles_and_scope_cardinality(self):
        self.manifest["clips"][0]["role"] = "caller"
        with self.assertRaisesRegex(ValueError, "caller audio"):
            self.replay()
        self.manifest["clips"][0]["role"] = "assistant"
        for scope, members in (("clip", self.group["clip_ids"]), ("excerpt-group", ["recommendation"]),
                               ("unknown", [])):
            self.group.update(scope=scope, clip_ids=members)
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "assessment scope"):
                self.replay()

    def test_external_table_rejects_changed_grade_and_ungraded_sample(self):
        column = "Selected voice"
        members = self.group["clip_ids"]
        scores = {**self.group["scores"], "Latest-utterance language following": None}
        self.group.pop("source_entry")
        self.group.update(source_column=column, score_max=self.group.pop("scale_max"), scores=scores)
        for clip, number in zip(self.manifest["clips"], [1, 3], strict=True):
            clip["sample_number"] = number
        rows = [["Criterion", "Other voice", column]]
        rows.extend([criterion, "3/5", "Not reported" if value is None else f"{value}/5"]
                    for criterion, value in scores.items())
        record = self.manifest_path.with_name("score-table.json")
        record.write_text(json.dumps({"source_table": rows, "source_member_ids": {column: members},
                                      "sample_scope": "Samples 01 and 03 only."}))
        self.group.update(source_file=str(record), source_sha256=hashlib.sha256(record.read_bytes()).hexdigest())
        self.replay()
        self.group["scores"] = {**scores, "Latest-utterance language following": 5}
        with self.assertRaisesRegex(ValueError, "scores differ"):
            self.replay()
        self.group["scores"] = scores
        self.manifest["clips"][1]["sample_number"] = 2
        with self.assertRaisesRegex(ValueError, "only samples 01 and 03"):
            self.replay()



class SpanishArticleParityTests(unittest.TestCase):
    def test_replay_inputs_match_the_article_recordings_prompts_and_scores(self):
        manifest, clips = read_listening_set(EXAMPLE / "fixtures/spanish_voice_design.json")
        viewer_path = EXAMPLE / "recorded-spanish-voice-design/comparison.html"
        viewer = viewer_path.read_text(encoding="utf-8")
        marker = '<script id="comparison-data" type="application/json">'
        shown, _ = json.JSONDecoder().raw_decode(viewer[viewer.index(marker) + len(marker):])
        self.assertEqual(list(clips), ["baseline", "peninsular", "madrid"])
        self.assertEqual(manifest["dimensions"], shown["dimensions"])
        recipes = re.findall(r'<template id="recipe-(\d+)">(.*?)</template>', viewer, re.DOTALL)
        self.assertEqual([key for key, _ in recipes], ["0", "1", "2"])
        self.assertNotIn(".innerHTML", viewer)
        previous_description = None
        means = []
        for index, (candidate, visible) in enumerate(zip(clips.values(), shown["candidates"], strict=True)):
            self.assertEqual(candidate["label"], visible["label"])
            self.assertEqual(candidate["duration_seconds"], visible["duration"])
            self.assertEqual(candidate["reasoning_summary"], visible["reasoningSummary"])
            source = re.search(r'<audio id="recording-' + str(index) + r'"[^>]*src="([^"]+)"', viewer).group(1)
            linked_audio = (viewer_path.parent / html.unescape(source)).resolve()
            self.assertEqual(linked_audio, candidate["path"].resolve())
            self.assertEqual(candidate["path"].read_bytes(), linked_audio.read_bytes())
            self.assertNotIn("recipe", visible)
            recipe = recipes[index][1]
            if index == 0:
                prompt = html.unescape(re.search(r'<blockquote>(.*?)</blockquote>', recipe).group(1))
                self.assertEqual(prompt, candidate["description"])
            else:
                changes = [(html.unescape(a), html.unescape(b)) for a, b in re.findall(
                    r'<del>(.*?)</del>.*?<ins>(.*?)</ins>', recipe
                )]
                self.assertEqual(changes, [(change["before"], change["after"]) for change in candidate["prompt_changes"]])
                for before, after in changes:
                    self.assertEqual(previous_description.count(before), 1)
                    previous_description = previous_description.replace(before, after, 1)
                self.assertEqual(previous_description, candidate["description"])
            previous_description = candidate["description"]
            self.assertEqual(len(candidate["windows"]), 3)
            for window, expected in zip(candidate["windows"], visible["windows"], strict=True):
                self.assertEqual((window["start"], window["end"]), (expected["start"], expected["end"]))
                self.assertAlmostEqual(window["end"] - window["start"], 25)
                self.assertLessEqual(window["end"], candidate["duration_seconds"])
                self.assertEqual(window["review"]["evidence"], expected["review"]["evidence"])
                for key, _ in manifest["dimensions"]:
                    self.assertEqual(window["review"][key]["score"], expected["review"][key]["score"])
            means.append(round(sum(w["review"]["accentFit"]["score"] for w in candidate["windows"]) / 3, 1))
        self.assertEqual(means, [1.3, 2.0, 5.0])


if __name__ == "__main__":
    unittest.main()
