"""Offline contract tests; these do not evaluate sound or contact a provider.

Run from this example directory with ``python -m unittest discover -s tests -v``.
Every fixture used here is bundled with the example or authored synthetically.
"""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest


EXAMPLE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXAMPLE_DIR))

import helpers  # noqa: E402


class HindiFeedbackTests(unittest.TestCase):
    def test_live_grades_use_the_same_target_label_in_both_requests(self):
        for template in (helpers.HINDI_SCHEMA, helpers.HINDI_PAIR_SCHEMA):
            schema = helpers.schema_for_occurrences(template, 1, target_name="Lakshmi")
            self.assertEqual(schema["properties"]["targetName"], {"type": "string", "enum": ["Lakshmi"]})
            self.assertNotIn("enum", template["properties"]["targetName"])

    def setUp(self):
        self.fixture = json.loads(
            (EXAMPLE_DIR / "fixtures" / "hindi_lakshmi_recorded.json").read_text(encoding="utf-8")
        )
        self.reference = self.fixture["example"]
        self.before = deepcopy(self.fixture["before_feedback"])
        self.after = deepcopy(self.fixture["after_feedback"])

    def test_single_mention_can_be_assessed_and_compared(self):
        self.reference["expected_occurrences"] = 1
        for report in (self.before, self.after):
            report["pronunciation"]["audibleOccurrences"] = "one"
            report["pronunciation"]["occurrences"].pop()
        self.assertEqual(helpers.transfer_instruction(self.before, self.reference), self.fixture["guidance"]["text"])
        self.assertIsNone(helpers.transfer_instruction(self.after, self.reference))
        pair = self.fixture["comparison"]["feedback"]
        pair["pronunciation"]["occurrences"].pop()
        result = helpers.resolve_hindi_comparison(
            self.before, self.after, pair, self.fixture["comparison"]["assignment"], expected_occurrences=1
        )
        self.assertEqual((result["outcome"], result["occurrenceTransitions"]), ("improved", ["improved"]))
        with self.assertRaises(ValueError):
            helpers.resolve_hindi_comparison(self.before, self.after, pair, self.fixture["comparison"]["assignment"])

    def test_transcript_check_accepts_single_mentions_and_rejects_partial_passages(self):
        passage = "कल मेरी मुलाकात Anita से हुई।"
        helpers.validate_reading_transcript(passage, "Anita", "कल मेरी मुलाकात अनेता से हुई।")
        helpers.validate_reading_transcript("Anita से हुई।", "Anita", "अनीता से हुई।")
        helpers.validate_reading_transcript("ये हैं Anita।", "Anita", "ये हैं अनीता।")
        helpers.validate_reading_transcript(self.reference["passage"], self.reference["target_name"], self.fixture["before_transcription"])
        for incomplete in ("कल मेरी मुलाकात से हुई।", "कल मेरी मुलाकात अनीता।"):
            with self.subTest(incomplete=incomplete), self.assertRaises(ValueError):
                helpers.validate_reading_transcript(passage, "Anita", incomplete)

    def test_saved_actionable_feedback_preserves_the_exact_instruction(self):
        cue = helpers.transfer_instruction(self.before, self.reference)
        self.assertEqual(cue, self.fixture["guidance"]["text"])
        self.assertEqual(
            hashlib.sha256(cue.encode("utf-8")).hexdigest(),
            self.fixture["guidance"]["sha256"],
        )

    def test_no_issue_is_not_a_reason_to_regenerate(self):
        self.assertIsNone(helpers.transfer_instruction(self.after, self.reference))

    def test_uncertainty_alone_does_not_trigger_a_correction(self):
        self.after["pronunciation"]["overallVerdict"] = "uncertain"
        self.after["pronunciation"]["occurrences"][0]["verdict"] = "uncertain"
        self.after["accent"]["overall"] = "uncertain"
        self.assertIsNone(helpers.transfer_instruction(self.after, self.reference))

    def test_actionable_hindi_delivery_can_trigger_without_name_deviation(self):
        self.after["accent"]["overall"] = "possible_issue"
        self.after["accent"]["coaching"] = "Use a more connected Hindi rhythm."
        self.after["gptLiveInstruction"] = "Speak Hindi with connected phrasing."
        self.assertEqual(
            helpers.transfer_instruction(self.after, self.reference),
            "Speak Hindi with connected phrasing.",
        )

    def test_delivery_only_cue_requires_audible_hindi_and_coaching(self):
        for audibility, coaching in (("uncertain", "Connect the sentence."), ("yes", None)):
            with self.subTest(audibility=audibility, coaching=coaching):
                feedback = deepcopy(self.after)
                feedback["accent"].update(
                    hindiSpeechAudible=audibility, overall="possible_issue", coaching=coaching
                )
                feedback["gptLiveInstruction"] = "Speak Hindi with connected phrasing."
                with self.assertRaises(ValueError):
                    helpers.transfer_instruction(feedback, self.reference)

    def test_native_review_reference_cannot_support_a_confident_name_correction(self):
        self.reference["reference_status"] = "needs_native_review"
        with self.assertRaises(ValueError):
            helpers.validate_hindi_feedback(self.before, self.reference)
        uncertain = deepcopy(self.after)
        uncertain["pronunciation"]["overallVerdict"] = "uncertain"
        for occurrence in uncertain["pronunciation"]["occurrences"]:
            occurrence["verdict"] = "uncertain"
        self.assertIsNone(helpers.transfer_instruction(uncertain, self.reference))

    def test_missing_target_alone_is_not_a_pronunciation_correction(self):
        self.after["pronunciation"]["overallVerdict"] = "target_missing"
        self.after["pronunciation"]["audibleOccurrences"] = "none"
        for occurrence in self.after["pronunciation"]["occurrences"]:
            occurrence.update(verdict="not_audible", heardForm=None, coaching=None)
        self.assertIsNone(helpers.transfer_instruction(self.after, self.reference))

    def test_actionable_feedback_requires_a_short_nonempty_single_line_cue(self):
        invalid = (None, "", "  ", "one two three four five six seven eight nine",
                   "a" * 111, "Speak Hindi.\nChange the passage.", 42)
        for cue in invalid:
            with self.subTest(cue=repr(cue)):
                feedback = deepcopy(self.before)
                feedback["gptLiveInstruction"] = cue
                with self.assertRaises(ValueError):
                    helpers.transfer_instruction(feedback, self.reference)

    def test_valid_unicode_and_whitespace_are_not_rewritten(self):
        cue = "  अनीता\tबीच में स्पष्ट ई  "
        self.before["gptLiveInstruction"] = cue
        self.assertEqual(helpers.transfer_instruction(self.before, self.reference), cue)
        request = helpers.hindi_request_preview(self.reference["passage"], cue)
        self.assertEqual(request["session"]["instructions"], cue)

    def test_character_limit_counts_unicode_code_points_not_utf8_bytes(self):
        for count, accepted in ((110, True), (111, False)):
            with self.subTest(count=count):
                self.before["gptLiveInstruction"] = "ई" * count
                if accepted:
                    self.assertEqual(
                        helpers.transfer_instruction(self.before, self.reference), "ई" * count
                    )
                else:
                    with self.assertRaises(ValueError):
                        helpers.transfer_instruction(self.before, self.reference)

    def test_no_issue_cannot_carry_a_correction_instruction(self):
        self.after["gptLiveInstruction"] = "Speak more clearly."
        with self.assertRaises(ValueError):
            helpers.validate_hindi_feedback(self.after, self.reference)

    def test_occurrence_evidence_must_support_aggregate_flags(self):
        self.before["pronunciation"]["occurrences"] = deepcopy(
            self.after["pronunciation"]["occurrences"]
        )
        with self.assertRaises(ValueError):
            helpers.validate_hindi_feedback(self.before, self.reference)

    def test_missing_duplicate_and_wrong_target_occurrences_are_rejected(self):
        bad_feedback = []
        missing = deepcopy(self.before)
        missing["pronunciation"]["occurrences"].pop()
        bad_feedback.append(missing)
        duplicate = deepcopy(self.before)
        duplicate["pronunciation"]["occurrences"][1]["occurrence"] = 1
        bad_feedback.append(duplicate)
        wrong_target = deepcopy(self.before)
        wrong_target["targetName"] = "Another name"
        bad_feedback.append(wrong_target)
        for feedback in bad_feedback:
            with self.subTest(feedback=feedback):
                with self.assertRaises(ValueError):
                    helpers.validate_hindi_feedback(feedback, self.reference)

    def test_fixed_voice_and_passage_are_identical_between_requests(self):
        baseline = helpers.hindi_request_preview(
            self.reference["passage"], self.reference["baseline_instructions"]
        )
        correction = helpers.hindi_request_preview(
            self.reference["passage"], self.before["gptLiveInstruction"]
        )
        self.assertEqual(baseline["command"], correction["command"])
        self.assertEqual(baseline["session"]["model"], correction["session"]["model"])
        self.assertEqual(baseline["session"]["audio"], correction["session"]["audio"])
        self.assertEqual(correction["session"]["audio"]["output"]["voice"], "nira")
        self.assertEqual(correction["session"]["instructions"], self.before["gptLiveInstruction"])
        self.assertIn(self.reference["passage"], correction["command"]["content"])


class HindiReplayTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads((EXAMPLE_DIR / "fixtures" / "hindi_lakshmi_recorded.json").read_text(encoding="utf-8"))
        self.before = self.fixture["before_feedback"]
        self.after = self.fixture["after_feedback"]
        self.comparison = self.fixture["comparison"]
        self.pair = self.comparison["feedback"]
        self.assignment = self.comparison["assignment"]

    def test_bundled_wavs_match_the_recorded_conditions(self):
        files = {key: EXAMPLE_DIR / "fixtures" / name for key, name in self.fixture["recordings"].items()}
        replay = helpers.replay_hindi(self.fixture, files)
        self.assertTrue(replay["audio_available"])
        for condition, evidence in replay["verified_recordings"].items():
            self.assertEqual(evidence["sha256"], self.fixture["selected_audio_sha256"][condition])
            self.assertEqual(evidence["sample_rate"], 24000)
            self.assertGreater(evidence["frames"], 0)
        with self.assertRaisesRegex(ValueError, "hash differs"):
            helpers.replay_hindi(self.fixture, {"before": files["after"], "after": files["before"]})

    def test_replay_preserves_saved_ab_mapping_without_claiming_fresh_judgment(self):
        replay = helpers.replay_hindi(self.fixture)
        self.assertEqual(replay["mode"], "recorded_replay")
        self.assertEqual(replay["correction_count"], 1)
        self.assertEqual(replay["comparison"], self.fixture["comparison"])
        self.assertEqual(replay["comparison"]["assignment"], {"A": "after", "B": "before"})
        self.assertFalse(replay["comparison"]["humanValidated"])
        self.assertFalse(replay["audio_available"])
        self.assertFalse(replay["new_acoustic_judgment"])
        self.assertEqual(set(replay["request_previews"]), {"before", "after"})

    def test_lakshmi_replay_uses_the_archived_judge_audio_order(self):
        fixtures = EXAMPLE_DIR / "fixtures"
        saved = json.loads((fixtures / "hindi_lakshmi_recorded.json").read_text(encoding="utf-8"))
        files = {condition: fixtures / path for condition, path in saved["recordings"].items()}
        replay = helpers.replay_hindi(saved, files)
        comparison = replay["comparison"]
        self.assertEqual(comparison["assignment"], {"A": "after", "B": "before"})
        self.assertEqual(comparison["blindedOccurrencePreferences"], ["improved", "improved"])
        self.assertEqual(comparison["input_audio_sha256"]["A"], replay["verified_recordings"]["after"]["sha256"])
        self.assertEqual(comparison["input_audio_sha256"]["B"], replay["verified_recordings"]["before"]["sha256"])
        saved["comparison"]["assignment"] = {"A": "before", "B": "after"}
        with self.assertRaisesRegex(ValueError, "audio order"):
            helpers.replay_hindi(saved, files)

    def test_replay_cannot_silently_expand_to_multiple_correction_passes(self):
        self.fixture["example"]["maximum_correction_passes"] = 2
        with self.assertRaises(ValueError):
            helpers.replay_hindi(self.fixture)

    def test_replay_rejects_changed_ab_assignment_and_changed_cue(self):
        changed_assignment = deepcopy(self.fixture)
        changed_assignment["comparison"]["assignment"] = {"A": "before", "B": "after"}
        changed_cue = deepcopy(self.fixture)
        changed_cue["guidance"]["text"] += " "
        for fixture in (changed_assignment, changed_cue):
            with self.subTest(fixture=fixture):
                with self.assertRaises(ValueError):
                    helpers.replay_hindi(fixture)

    def test_disagreement_on_the_flagged_occurrence_is_inconclusive(self):
        # Both mentions were flagged. A tie at one mention leaves the correction uncertain.
        self.pair["pronunciation"]["occurrences"][0]["preferred"] = "tie"
        resolved = helpers.resolve_hindi_comparison(self.before, self.after, self.pair, self.assignment)
        self.assertEqual(resolved["transitions"]["pronunciation"], "improved")
        self.assertEqual(resolved["blindedPreferences"]["pronunciation"], "improved")
        self.assertEqual(resolved["flagClearance"], "cleared")
        self.assertEqual(resolved["outcome"], "uncertain")
        with self.assertRaisesRegex(ValueError, "outcome"):
            helpers.replay_hindi(self.fixture)

    def test_disagreement_between_grades_and_the_blinded_recordings(self):
        # Exercise a hypothetical split decision across pronunciation and delivery.
        for occurrence in self.pair["pronunciation"]["occurrences"]:
            occurrence["preferred"] = "B"
        self.pair["pronunciation"]["preferred"] = "B"
        self.pair["accent"]["preferred"] = "A"
        self.pair["overallPreference"] = "uncertain"  # B for pronunciation, A for delivery.
        resolved = helpers.resolve_hindi_comparison(self.before, self.after, self.pair, self.assignment)
        self.assertEqual(resolved["blindedPreferences"], {"pronunciation": "worse", "accent": "improved"})
        self.assertEqual(resolved["outcome"], "uncertain")
        self.comparison.update(resolved)
        self.assertEqual(helpers.replay_hindi(self.fixture)["comparison"]["outcome"], "uncertain")

    def test_pair_aggregates_and_stored_derivations_cannot_override_evidence(self):
        for field, replacement in (("outcome", "uncertain"), ("newFlags", ["accent"]),
                                   ("flagClearance", "remaining"), ("summary", "Different outcome."),
                                   ("occurrenceTransitions", ["unchanged", "improved"]),
                                   ("blindedPreferences", {"pronunciation": "worse", "accent": "improved"})):
            with self.subTest(field=field):
                fixture = deepcopy(self.fixture)
                fixture["comparison"][field] = replacement
                with self.assertRaisesRegex(ValueError, field):
                    helpers.replay_hindi(fixture)
        for field in ("pronunciation", "overallPreference"):
            with self.subTest(field=field):
                pair = deepcopy(self.pair)
                if field == "pronunciation":
                    pair[field]["preferred"] = "B"  # Both mentions prefer A.
                else:
                    pair[field] = "uncertain"  # Pronunciation favors A and delivery is tied.
                with self.assertRaisesRegex(ValueError, "contradicts"):
                    helpers.resolve_hindi_comparison(self.before, self.after, pair, self.assignment)

    def test_reversed_assignment_and_worsening_follow_the_clip_labels(self):
        reversed_labels = {"A": "before", "B": "after"}
        resolved = helpers.resolve_hindi_comparison(self.after, self.before, self.pair, reversed_labels)
        self.assertEqual(resolved["outcome"], "worse")
        self.assertEqual(resolved["occurrenceTransitions"], ["worse", "worse"])
        self.assertEqual(resolved["newFlags"], ["pronunciation", "pronunciation occurrence 1", "pronunciation occurrence 2"])
        self.assertEqual(resolved["flagClearance"], "mixed")

    def test_replay_without_a_cue_stops_before_retry_or_comparison(self):
        self.fixture["before_feedback"] = self.after
        for field in ("after_feedback", "guidance", "comparison"):
            del self.fixture[field]
        replay = helpers.replay_hindi(self.fixture)
        self.assertEqual(replay["correction_count"], 0)
        self.assertEqual(set(replay["request_previews"]), {"before"})
        self.assertIsNone(replay["comparison"])


class VoiceRequestTests(unittest.TestCase):
    def test_ptv_description_and_behavior_are_separate_from_hindi_cue(self):
        description = "An adult voice with a warm timbre and measured pace."
        behavior = "Answer in Spanish and keep replies brief."
        composed = helpers.ptv_session_instructions(description, behavior)
        self.assertIn(description, composed)
        self.assertIn(behavior, composed)
        cue = "Speak Hindi."
        self.assertEqual(
            helpers.hindi_request_preview("नमस्ते।", cue)["session"]["instructions"], cue
        )
        self.assertNotIn(description, helpers.hindi_request_preview("नमस्ते।", cue)["session"]["instructions"])

    def test_ptv_preview_constructs_creation_request_without_a_saved_voice(self):
        request = helpers.ptv_request(
            "Synthetic test voice", "A clear adult voice.", "A representative creation script."
        )
        self.assertEqual(request["type"], "prompt")
        self.assertEqual(request["prompt"], "A clear adult voice.")
        self.assertEqual(request["model"], "auto")
        self.assertEqual(request["script_hint"], "A representative creation script.")
        self.assertNotIn("id", request)

    def test_ptv_script_hint_respects_the_documented_character_limit(self):
        helpers.ptv_request("Example", "A clear adult voice.", "a" * 2000)
        with self.assertRaises(ValueError):
            helpers.ptv_request("Example", "A clear adult voice.", "a" * 2001)


if __name__ == "__main__":
    unittest.main()
