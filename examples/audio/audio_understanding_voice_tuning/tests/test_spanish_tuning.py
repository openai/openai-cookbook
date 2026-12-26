"""Exercise the iterative voice workflow with synthetic WAVs and mocked API calls."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spanish_tuning as tuning

EXAMPLE = Path(__file__).resolve().parents[1]


def wav_bytes(sample=0, seconds=90):
    stream = BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
        wav.writeframes(sample.to_bytes(2, "little") * (seconds * 1000))
    return stream.getvalue()


def review(accent, naturalness=4):
    result = {key: {"score": score, "reason": "Audible in this excerpt."} for key, score in
              zip(tuning.DIMENSIONS, (accent, naturalness, 4, 5, 5), strict=True)}
    result["evidence"] = [{"seconds": 1, "quote": "ciudad", "observation": "The c sounds like s."}]
    return result


def candidate(accent, naturalness=4):
    return {"windows": [{"start": i * 25, "end": (i + 1) * 25, "review": review(accent, naturalness)} for i in range(3)]}


def proposal(before, after):
    return {"decision": "edit", "reason": "Make the regional brief clearer.", "edits": [{
        "before": before, "after": after, "criterion": "accentFit", "window_index": 0,
        "evidence_index": 0, "rationale": "The cited pronunciation differs from the requested regional variety.",
    }]}


class SpanishSelectionTests(unittest.TestCase):
    def test_long_reading_allows_small_differences_but_rejects_missing_text(self):
        text = " ".join(f"palabra{i}" for i in range(200))
        heard = text.replace("palabra30 ", "palabra30 a ")
        check = tuning.reading_coverage(text, heard)
        self.assertTrue(check["accepted"])
        self.assertEqual(check["differences"], [{"expected": "", "heard": "a"}])
        self.assertFalse(tuning.reading_coverage(text, text.replace("palabra30 palabra31 palabra32 ", ""))["accepted"])
        self.assertFalse(tuning.reading_coverage(text, text.rsplit(" ", 1)[0])["accepted"])
        changed = text
        for i in range(10, 60, 10):
            changed = changed.replace(f"palabra{i} ", "diferente ")
        self.assertFalse(tuning.reading_coverage(text, changed)["accepted"])

    def test_reading_failure_preserves_the_transcript_for_review(self):
        with TemporaryDirectory() as temp, patch.object(tuning, "assess", return_value="Only the start.") as assess:
            with self.assertRaises(ValueError):
                tuning.check_reading(wav_bytes(), model="test", passage="Only the start and a missing ending.", destination=temp)
            self.assertEqual((Path(temp) / "transcript.txt").read_text(encoding="utf-8"), "Only the start.")
            self.assertFalse(json.loads((Path(temp) / "reading-check.json").read_text(encoding="utf-8"))["accepted"])
            self.assertNotIn("missing ending", str(assess.call_args))

    def test_proposal_request_uses_current_evidence_and_preserves_edits(self):
        best = {**candidate(2), "description": "Speaks Spanish."}
        proposed = proposal("Spanish", "Peninsular Spanish")
        response = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(proposed)}]}]}
        with TemporaryDirectory() as temp, patch("live_audio._key", return_value="test"), \
             patch("live_audio._post", return_value=response) as post:
            destination = Path(temp) / "proposal"
            result = tuning.propose_description(best, brief="Peninsular Spanish.", targets=tuning.DEFAULT_TARGETS,
                model="test-model", instructions="Use the audio evidence.", history=[], destination=destination)
            self.assertEqual(result, proposed)
            self.assertEqual(json.loads((destination / "proposal.json").read_text(encoding="utf-8")), proposed)
        body = post.call_args.args[1]
        task = json.loads(body["input"][0]["content"][0]["text"])
        self.assertEqual(task["description"], best["description"])
        self.assertEqual(task["audio_assessments"], best["windows"])
        self.assertEqual(set(task), {"brief", "targets", "description", "audio_assessments", "previous_attempts"})
        self.assertTrue(body["text"]["format"]["strict"])
        self.assertFalse(body["store"])

    def test_windows_follow_each_recording_duration(self):
        self.assertEqual(tuning.excerpt_ranges(90), [(0, 25), (32.5, 57.5), (65, 90)])
        self.assertEqual(tuning.excerpt_ranges(140)[-1], (115, 140))
        with self.assertRaises(ValueError):
            tuning.excerpt_ranges(74)

    def test_unknown_regression_and_late_excerpt_cannot_be_hidden_by_mean(self):
        best = candidate(2)
        self.assertTrue(tuning.improves(candidate(3), best))
        self.assertFalse(tuning.improves(candidate(5, 3), best))
        self.assertFalse(tuning.improves(candidate(2), best))
        late_drop = candidate(5)
        late_drop["windows"][-1]["review"]["accentFit"]["score"] = 1
        self.assertFalse(tuning.improves(late_drop, best))
        self.assertFalse(tuning.reaches_target(late_drop, tuning.DEFAULT_TARGETS))
        unknown = candidate(None)
        self.assertIsNone(tuning.score_summary(unknown))
        self.assertFalse(tuning.improves(unknown, best))

    def test_patches_require_real_text_and_timestamped_shortfalls(self):
        good = proposal("Spanish", "Peninsular Spanish")
        self.assertEqual(tuning.apply_edits("Speaks Spanish.", good, candidate(2), tuning.DEFAULT_TARGETS), "Speaks Peninsular Spanish.")
        mutations = [
            {"before": "not in the prompt"}, {"evidence_index": 9}, {"window_index": -1},
            {"criterion": "clarity"}, {"after": "Spanish"},
        ]
        for mutation in mutations:
            bad = deepcopy(good)
            bad["edits"][0].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                tuning.apply_edits("Speaks Spanish.", bad, candidate(2), tuning.DEFAULT_TARGETS)
        invalid_time = candidate(2)
        invalid_time["windows"][0]["review"]["evidence"][0]["seconds"] = 26
        with self.assertRaises(ValueError):
            tuning.apply_edits("Speaks Spanish.", good, invalid_time, tuning.DEFAULT_TARGETS)


class SpanishLoopTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "run"
        self.study = json.loads((EXAMPLE / "fixtures/spanish_voice_design.json").read_text(encoding="utf-8"))
        self.description = self.study["clips"][0]["description"]
        self.settings = dict(destination=self.root, rubric="Blind Spanish rubric.",
                             proposal_instructions="Suggest grounded description edits.",
                             evaluator_model="test-evaluator", live_model="test-live", max_rounds=3, patience=2)

    def run_mocked(self, grades, proposals, **overrides):
        # Every triple of assessments belongs to a newly recorded voice.
        with patch.object(tuning, "live_websocket_client"), \
             patch.object(tuning, "create_voice", side_effect=[f"voice_test{i}" for i in range(5)]) as create, \
             patch.object(tuning, "render_passage", side_effect=[wav_bytes(i + 1) for i in range(5)]) as render, \
             patch.object(tuning, "check_reading", return_value=self.study["passage"]), \
             patch.object(tuning, "assess", side_effect=[deepcopy(r) for r in grades for _ in range(3)]) as assess, \
             patch.object(tuning, "propose_description", side_effect=proposals) as propose:
            result = tuning.run_voice_tuning(self.study, **{**self.settings, **overrides})
        return result, create, render, assess, propose

    def test_full_loop_grades_new_audio_and_reaches_target(self):
        result, create, render, assess, propose = self.run_mocked(
            [review(1), review(2), review(5)],
            [proposal("Spanish naturally", "Peninsular Spanish naturally"),
             proposal("Peninsular Spanish naturally", "Spanish from Madrid naturally")])
        self.assertEqual((result["stop_reason"], result["best_round"]), ("target_reached", 2))
        self.assertEqual([r["parent_round"] for r in result["rounds"]], [None, 0, 1])
        self.assertEqual((create.call_count, render.call_count, assess.call_count, propose.call_count), (3, 3, 9, 2))
        self.assertEqual(result["config"]["generation"]["model"], "test-live")
        for call in assess.call_args_list:
            self.assertEqual(call.args[0][0][0], "Recording")
            self.assertNotIn("description", call.kwargs)
            self.assertEqual(call.kwargs["instructions"], "Blind Spanish rubric.")
        self.assertNotEqual(assess.call_args_list[0].args[0][0][1], assess.call_args_list[3].args[0][0][1])
        for call in render.call_args_list:
            self.assertEqual(call.args[0], self.study["passage"])
            self.assertEqual(call.kwargs["instructions"], self.study["generation"]["session_instructions"])
        self.assertTrue((self.root / result["rounds"][-1]["audio"]).is_file())
        self.assertEqual(json.loads((self.root / "run.json").read_text(encoding="utf-8"))["best_round"], 2)

    def test_rejected_candidate_does_not_become_next_parent(self):
        result, _, _, _, propose = self.run_mocked(
            [review(2), review(5, 3), review(3)],
            [proposal("Spanish naturally", "Peninsular Spanish naturally"),
             proposal("Spanish naturally", "Spanish from Madrid naturally")], max_rounds=2)
        self.assertFalse(result["rounds"][1]["retained"])
        self.assertEqual(result["rounds"][2]["parent_round"], 0)
        self.assertEqual(propose.call_args_list[1].args[0]["description"], self.description)
        self.assertEqual((result["best_round"], result["stop_reason"]), (2, "round_limit"))

    def test_plateau_and_unknown_stop_without_spending_remaining_rounds(self):
        result, create, *_ = self.run_mocked(
            [review(2), review(2), review(1)],
            [proposal("Spanish naturally", "Peninsular Spanish naturally"),
             proposal("Spanish naturally", "Spanish from Madrid naturally")])
        self.assertEqual((result["stop_reason"], result["best_round"], create.call_count), ("no_further_improvement", 0, 3))
        unknown_root = self.root.parent / "unknown"
        result, create, _, _, propose = self.run_mocked([review(None)], [], destination=unknown_root)
        self.assertEqual(result["stop_reason"], "insufficient_evidence")
        self.assertIsNone(result["best_round"])
        self.assertEqual(create.call_count, 1)
        propose.assert_not_called()

    def test_existing_voice_is_reused_for_baseline_and_target_stops_immediately(self):
        result, create, render, _, propose = self.run_mocked([review(5)], [],
            baseline_voice_id="voice_existing", baseline_description="My own Spanish description.")
        create.assert_not_called()
        propose.assert_not_called()
        self.assertEqual(render.call_args.kwargs["voice"], "voice_existing")
        self.assertIsNone(result["rounds"][0]["creation_request"])
        self.assertEqual(result["stop_reason"], "target_reached")

    def test_keep_and_repeated_description_stop_before_creation(self):
        result, create, *_ = self.run_mocked([review(2)], [{"decision": "keep", "edits": [], "reason": "No supported change."}])
        self.assertEqual(result["stop_reason"], "no_supported_edit")
        self.assertEqual(create.call_count, 1)
        result, create, *_ = self.run_mocked([review(2), review(3)], [
            proposal("Spanish naturally", "Peninsular Spanish naturally"),
            proposal("Peninsular Spanish naturally", "Spanish naturally")], destination=self.root.parent / "repeat")
        self.assertEqual(result["stop_reason"], "repeated_description")
        self.assertEqual(create.call_count, 2)

    def test_incomplete_reading_preserves_files_and_does_not_grade_or_continue(self):
        with patch.object(tuning, "live_websocket_client"), \
             patch.object(tuning, "create_voice", return_value="voice_new"), \
             patch.object(tuning, "render_passage", return_value=wav_bytes()), \
             patch.object(tuning, "check_reading", side_effect=ValueError("Incomplete reading")), \
             patch.object(tuning, "assess") as assess, self.assertRaises(ValueError):
            tuning.run_voice_tuning(self.study, **self.settings)
        assess.assert_not_called()
        state = json.loads((self.root / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "failed")
        self.assertTrue((self.root / "round-00/recording.wav").is_file())

    def test_missing_client_stops_before_creating_a_voice_or_run(self):
        with (
            patch.dict(sys.modules, {"websocket": None}),
            patch.object(tuning, "create_voice") as create,
            self.assertRaisesRegex(RuntimeError, "websocket-client"),
        ):
            tuning.run_voice_tuning(self.study, **self.settings)
        create.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_invalid_settings_and_existing_destination_make_no_calls(self):
        for settings in ({"max_rounds": 0}, {"patience": 0}, {"baseline_voice_id": "voice_existing"},
                         {"targets": {"accentFit": 5}}):
            with self.subTest(settings=settings), patch.object(tuning, "create_voice") as create, self.assertRaises(ValueError):
                tuning.run_voice_tuning(self.study, **{**self.settings, **settings})
            create.assert_not_called()
        self.root.mkdir()
        with patch.object(tuning, "create_voice") as create, self.assertRaises(FileExistsError):
            tuning.run_voice_tuning(self.study, **self.settings)
        create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
