"""Offline tests for evidence-grounded edits and recorded voice creation inputs."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conversation_eval as evaluation
import experiments
import live_audio
import prompt_tuning as t
from test_conversation_eval import grade



def recipe():
    return json.loads((Path(t.__file__).parent / 'fixtures/dual_prompt_recipe.json').read_text(encoding="utf-8"))


def evidence():
    row = grade(1, 'partial_pass')
    row['quality']['naturalness'] = 'partial_pass'
    return {'turns': [row]}


def proposal(target='system_prompt', criterion='language_consistency'):
    assessment = evidence()
    index = next(i for i, e in enumerate(assessment['turns'][0]['evidence']) if e['criterion'] == criterion)
    return {'decision': 'edit', 'edits': [{'target': target, 'turn_id': 't1', 'criterion': criterion,
             'evidence_index': index, 'patch': 'Keep the selected language through closing phrases.',
             'rationale': 'The cited phrase changes language.'}], 'limitations': 'One recorded case, not a cause or reliability claim.'}


class ProposalTests(unittest.TestCase):
    def test_runtime_language_edit_preserves_originals_and_creation_hint(self):
        original = recipe()
        candidate = t.apply_proposal(original, proposal(), evidence())
        self.assertEqual(candidate['system_prompt_v0'], original['system_prompt_v0'])
        self.assertEqual(candidate['voice_description_v0'], original['voice_description_v0'])
        self.assertEqual(candidate['script_hint'], original['script_hint'])
        self.assertEqual(candidate['voice_description_delta_v1'], '')
        self.assertIn('closing phrases', candidate['system_prompt_delta_v1'])
        self.assertEqual(original['status'], 'untested_starting_hypotheses')
        self.assertIn('not_validated', candidate['status'])

    def test_language_policy_cannot_be_put_into_voice_description(self):
        with self.assertRaisesRegex(ValueError, 'system prompt'):
            t.validate_proposal(proposal(target='voice_description'), evidence())

    def test_acoustic_shortfall_can_support_a_voice_or_runtime_delivery_trial(self):
        for target in ('system_prompt', 'voice_description'):
            item = proposal(target, 'naturalness')
            item['edits'][0]['patch'] = 'Use connected phrases with pauses at clause boundaries.'
            self.assertEqual(t.validate_proposal(item, evidence()), item)

    def test_full_pass_unknown_or_bad_capture_cannot_justify_an_edit(self):
        for label in ('full_pass', 'insufficient_evidence', 'not_applicable'):
            assessment = evidence()
            assessment['turns'][0]['quality']['naturalness'] = label
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, 'cannot justify'):
                t.validate_proposal(proposal('voice_description', 'naturalness'), assessment)
        assessment = evidence()
        assessment['turns'][0]['response_coverage'] = 'incomplete'
        with self.assertRaisesRegex(ValueError, 'capture coverage'):
            t.validate_proposal(proposal(), assessment)

    def test_invented_or_unrelated_evidence_cannot_support_a_patch(self):
        item = proposal()
        item['edits'][0]['evidence_index'] = 999
        with self.assertRaisesRegex(ValueError, 'existing assessment'):
            t.validate_proposal(item, evidence())
        item['edits'][0]['evidence_index'] = 1
        with self.assertRaisesRegex(ValueError, 'matching, timestamped'):
            t.validate_proposal(item, evidence())

    def test_keep_has_no_edits_and_does_not_require_voice_creation(self):
        item = {'decision': 'keep', 'edits': [], 'limitations': 'No confirmed shortfall.'}
        candidate = t.apply_proposal(recipe(), item, evidence())
        with patch.object(live_audio, '_post') as send, self.assertRaisesRegex(ValueError, 'Reuse the existing'):
            t.create_voice_candidates(candidate, 'unused')
        send.assert_not_called()

    def test_proposal_request_uses_saved_audio_evidence_without_making_audio_judgment_again(self):
        response = {'status': 'completed', 'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': json.dumps(proposal())}]}]}
        with tempfile.TemporaryDirectory() as temporary, patch.object(live_audio, '_key', return_value='test'), patch.object(
            live_audio, '_post', return_value=response
        ) as send:
            folder = Path(temporary) / 'proposal'
            result = t.propose_prompt_edits(evidence(), recipe(), model='eval', destination=folder)
            body = send.call_args.args[1]
            content = body['input'][0]['content']
            self.assertEqual([c['type'] for c in content], ['input_text'])
            self.assertIn('audio_assessment', content[0]['text'])
            self.assertEqual(json.loads((folder / 'proposal.json').read_text(encoding="utf-8")), result)
            self.assertEqual(body['text']['format']['schema'], t.proposal_schema())


class VoiceCreationTests(unittest.TestCase):
    def test_both_voice_descriptions_share_one_hint_and_preserve_requests_ids(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(live_audio, '_key', return_value='test'), patch.object(
            live_audio, '_post', side_effect=[{'id': 'voice_original', 'created_at': 1}, {'id': 'voice_candidate', 'created_at': 2}]
        ) as send:
            folder = Path(temporary) / 'voices'
            voices = t.create_voice_candidates(recipe(), folder)
            a, b = [call.args[1] for call in send.call_args_list]
            self.assertEqual(a['script_hint'], b['script_hint'])
            self.assertNotEqual(a['prompt'], b['prompt'])
            self.assertNotIn('Generate <|SpawnThinking|>', a['prompt'])
            self.assertEqual([v['voice_id'] for v in voices], ['voice_original', 'voice_candidate'])
            self.assertEqual(json.loads((folder / 'custom-v2-request.json').read_text(encoding="utf-8")), b)
            self.assertEqual(json.loads((folder / 'voices.json').read_text(encoding="utf-8")), voices)
            self.assertEqual(voices[1]['creation_parameters'], b)

    def test_failed_second_creation_preserves_first_voice_record(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(live_audio, '_key', return_value='test'), patch.object(
            live_audio, '_post', side_effect=[{'id': 'voice_original'}, RuntimeError('creation failed')]
        ):
            folder = Path(temporary) / 'voices'
            with self.assertRaises(RuntimeError):
                t.create_voice_candidates(recipe(), folder)
            saved = json.loads((folder / 'voices.json').read_text(encoding="utf-8"))
            self.assertEqual([v['voice_id'] for v in saved], ['voice_original'])
            self.assertTrue((folder / 'custom-v2-request.json').exists())

    def test_recipe_has_bilingual_sample_and_documented_delegation_in_both_runtime_variants(self):
        prompts = t.expanded_prompts(recipe())
        self.assertIn('We can', prompts['script_hint'])
        self.assertIn('خلنا', prompts['script_hint'])
        self.assertLessEqual(len(prompts['script_hint']), 2000)
        for field in ('system_v0', 'system_v1'):
            for heading in ('Backchannel policy:', 'Interruption policy:', 'Delegation policy:'):
                self.assertIn(heading, prompts[field])
            self.assertIn('Generate <|SpawnThinking|>', prompts[field])
        self.assertNotIn('Generate <|SpawnThinking|>', prompts['voice_v1'])


class CaptureReviewTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.source = Path(root.name) / "capture"
        self.source.mkdir()
        self.destination = self.source.parent / "review"
        self.config = {
            "model": "gpt-live-1.2", "voice_id": "voice_source",
            "behavior_system_prompt": "ACTUAL_RUNTIME_POLICY",
            "system_prompt": "ACTUAL_RUNTIME_POLICY\n\nVoice description:\nSource voice description.",
            "prompt_to_voice_prompt": "Source voice description.",
            "prompt_to_voice_script_hint": "Original source sample.", "script_hint_status": "recorded"
        }
        self.record = {"status": "captured_requires_review", "config": self.config,
                       "turns": [{"review": "complete"}]}
        self.grader = self.enterContext(patch.object(evaluation, "grade_conversation", return_value=evidence()))
        self.proposer = self.enterContext(patch.object(t, "propose_prompt_edits", return_value=proposal()))
        self.send = self.enterContext(patch.object(live_audio, "_post",
            side_effect=[{"id": "voice_d0"}, {"id": "voice_d1"}]))
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": "test"}, clear=True))

    def review(self, model="gpt-live-1.2"):
        path = self.source / "run.json"
        evaluation.write_json(path, self.record)
        before = path.read_bytes()
        try:
            return experiments.review_capture(self.source, model=model, evaluator="eval",
                                              destination=self.destination)
        finally:
            self.assertEqual(before, path.read_bytes())

    def test_saved_source_with_a_different_model_stops_before_api_calls(self):
        self.config["model"] = "gpt-live-1"
        with self.assertRaisesRegex(ValueError, "saved capture uses"):
            self.review()
        self.grader.assert_not_called()
        self.proposer.assert_not_called()
        self.send.assert_not_called()

    def test_original_model_can_still_be_selected_for_a_saved_source(self):
        self.config["model"] = "gpt-live-1"
        self.check_round(model="gpt-live-1")

    def test_system_only_round_reuses_original_voice_and_prompt(self):
        self.check_round()

    def test_both_prompt_round_retains_original_baseline_beside_new_voice_pair(self):
        self.check_round(both=True)

    def test_incomplete_or_ambiguous_capture_refused_before_spending(self):
        for turns in ([], [{}], [{"review": "pending"}]):
            self.record["turns"] = turns
            with self.assertRaises(ValueError):
                self.review()
        self.record["turns"] = [{"review": "complete"}]
        for key in ("behavior_system_prompt", "prompt_to_voice_prompt", "system_prompt"):
            with patch.dict(self.config, {key: ""}), self.assertRaises(ValueError):
                self.review()
        self.destination.mkdir()
        with self.assertRaises(FileExistsError):
            self.review()
        self.grader.assert_not_called()
        self.proposer.assert_not_called()

    def check_round(self, *, both=False, model="gpt-live-1.2"):
        if both:
            extra = proposal("voice_description", "naturalness")["edits"][0]
            extra["patch"] = "Use connected Khaleeji phrases without isolated word pauses."
            self.proposer.return_value["edits"].append(extra)
        original, assessment, suggested = self.review(model)
        self.grader.assert_called_once()
        self.proposer.assert_called_once()
        self.send.assert_not_called()
        self.assertEqual(original["source_configuration_sha256"], evaluation.digest(self.config))
        revised = t.apply_proposal(original, suggested, assessment)
        voices = []
        if both:
            with self.assertRaises(ValueError):
                experiments.matrix(revised)
            voices = t.create_voice_candidates(revised, self.destination / "voices")
            self.assertEqual(voices[0]["script_hint"], voices[1]["script_hint"])
            with self.assertRaises(ValueError):
                experiments.matrix(revised, candidates=voices[:1])
            with self.assertRaises(ValueError):
                experiments.matrix(revised, candidates=voices[::-1])
        configs, baseline = experiments.matrix(revised, candidates=voices)
        self.assertEqual(baseline, "source-baseline-voice__baseline")
        row = next(item for item in configs if item["version"] == baseline)
        self.assertEqual(row["system_prompt"], self.config["system_prompt"])
        self.assertEqual(row["voice_id"], self.config["voice_id"])
        self.assertEqual({row["model"] for row in configs}, {model})
        self.assertTrue(all(row["configured"] for row in configs))
        self.assertEqual(self.send.call_count, 2 if both else 0)
        self.assertEqual(len(configs), 8 if both else 4)


if __name__ == "__main__":
    unittest.main()
