"""Offline tests for evidence-grounded edits and recorded voice creation inputs."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import live_audio
import prompt_tuning as t
from test_conversation_eval import grade

NOTEBOOK = Path(__file__).resolve().parents[2] / 'audio_understanding_voice_tuning.ipynb'


def recipe():
    return json.loads((Path(t.__file__).parent / 'fixtures/dual_prompt_recipe.json').read_text())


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
            self.assertEqual(json.loads((folder / 'proposal.json').read_text()), result)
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
            self.assertEqual(json.loads((folder / 'custom-v2-request.json').read_text()), b)
            self.assertEqual(json.loads((folder / 'voices.json').read_text()), voices)
            self.assertEqual(voices[1]['creation_parameters'], b)

    def test_failed_second_creation_preserves_first_voice_record(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(live_audio, '_key', return_value='test'), patch.object(
            live_audio, '_post', side_effect=[{'id': 'voice_original'}, RuntimeError('creation failed')]
        ):
            folder = Path(temporary) / 'voices'
            with self.assertRaises(RuntimeError):
                t.create_voice_candidates(recipe(), folder)
            saved = json.loads((folder / 'voices.json').read_text())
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


class NotebookWorkflowTests(unittest.TestCase):
    def exercise(self, both, *, model="gpt-live-1.1", source_model=None):
        from contextlib import redirect_stdout
        from datetime import datetime, timezone
        from io import StringIO
        import os
        from unittest.mock import Mock
        import conversation_eval as c
        example = Path(t.__file__).parent
        cells = json.loads(NOTEBOOK.read_text())['cells']
        review = '\n\n'.join(''.join(x['source']) for x in cells if 'dual-review' in x.get('metadata', {}).get('tags', []))
        creation = '\n\n'.join(''.join(x['source']) for x in cells if 'voice-candidates' in x.get('metadata', {}).get('tags', []))
        setup = '\n\n'.join(''.join(x['source']) for x in cells if 'matrix-setup' in x.get('metadata', {}).get('tags', []))
        proposed = proposal()
        if both:
            extra = proposal('voice_description', 'naturalness')['edits'][0]
            extra['patch'] = 'Use connected Khaleeji phrases without isolated word pauses.'
            proposed['edits'].append(extra)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            capture = root / 'source'
            capture.mkdir()
            config = {'model': source_model or model, 'voice_id': 'voice_source',
                      'behavior_system_prompt': 'ACTUAL_RUNTIME_POLICY',
                      'system_prompt': 'ACTUAL_RUNTIME_POLICY\n\nVoice description:\nSource voice description.',
                      'prompt_to_voice_prompt': 'Source voice description.',
                      'prompt_to_voice_script_hint': 'Original source sample.', 'script_hint_status': 'recorded'}
            c.write_json(capture / 'run.json', {'status': 'captured_requires_review',
                                              'config': config, 'turns': [{'review': 'complete'}]})
            review = review.replace('RUN_DUAL_PROMPT_REVIEW = False', 'RUN_DUAL_PROMPT_REVIEW = True')
            review = review.replace('APPLY_AUDIO_PROPOSAL = False', 'APPLY_AUDIO_PROPOSAL = True')
            review = review.replace('RUN_CREATE_DUAL_VOICES = False', f'RUN_CREATE_DUAL_VOICES = {both}')
            review = review.replace('DUAL_REVIEW_CAPTURE = None', 'DUAL_REVIEW_CAPTURE = ' + repr(str(capture)))
            namespace = {'prompt_recipe': recipe(), 'Path': Path, 'json': json, 'os': os,
                         'datetime': datetime, 'timezone': timezone, 'example_dir': root,
                         'live_model': model, 'evaluator_model': 'eval', 'grade_conversation': Mock(return_value=evidence()),
                         'audio_judge_instructions': 'Blind judge', 'rubric_config': {},
                         'digest': c.digest, 'write_json': c.write_json, 'voice_id': 'marin',
                         'fixtures': example / 'fixtures', 'suite': {'cases': []}, 'REPEATS': 2,
                         'show_prompt': lambda *args, **kwargs: None}
            with patch.dict(os.environ, {}, clear=True), patch.object(t, 'propose_prompt_edits', return_value=proposed) as propose, patch.object(
                live_audio, '_key', return_value='test'
            ), patch.object(live_audio, '_post', side_effect=[{'id': 'voice_d0'}, {'id': 'voice_d1'}]) as send, redirect_stdout(StringIO()):
                if config['model'] != model:
                    with self.assertRaisesRegex(ValueError, 'saved capture uses'):
                        exec(review, namespace)
                    namespace['grade_conversation'].assert_not_called()
                    propose.assert_not_called()
                    send.assert_not_called()
                    self.assertEqual(json.loads((capture / 'run.json').read_text())['config'], config)
                    return
                exec(review, namespace)
                exec(creation, namespace)
                exec(setup, namespace)
            self.assertEqual(namespace['matrix_baseline'], 'source-baseline-voice__baseline')
            baseline = next(row for row in namespace['matrix_configs'] if row['version'] == namespace['matrix_baseline'])
            self.assertEqual(baseline['system_prompt'], config['system_prompt'])
            self.assertEqual(baseline['voice_id'], config['voice_id'])
            self.assertEqual({row['model'] for row in namespace['matrix_configs']}, {model})
            self.assertEqual(json.loads((capture / 'run.json').read_text())['config'], config)
            self.assertTrue(all(row['configured'] for row in namespace['matrix_configs']))
            if both:
                self.assertEqual(send.call_count, 2)
                self.assertEqual(len(namespace['matrix_configs']), 8)  # Six cells plus the actual source voice.
                self.assertEqual(namespace['dual_voice_records'][0]['script_hint'], namespace['dual_voice_records'][1]['script_hint'])
            else:
                send.assert_not_called()
                self.assertEqual(len(namespace['matrix_configs']), 4)  # Stock and source voice under S0/S1.

    def test_saved_source_with_a_different_model_stops_before_api_calls(self):
        self.exercise(both=False, model='gpt-live-1.1', source_model='gpt-live-1')

    def test_original_model_can_still_be_selected_for_a_saved_source(self):
        self.exercise(both=False, model='gpt-live-1')

    def test_system_only_round_reuses_original_voice_and_prompt(self):
        self.exercise(both=False)

    def test_both_prompt_round_retains_original_baseline_beside_new_voice_pair(self):
        self.exercise(both=True)


class NotebookStageBoundaryTests(unittest.TestCase):
    """Development must not spend the held-out/stress budget before validation."""

    def stage_source(self, tag):
        return '\n\n'.join(
            ''.join(cell['source']) for cell in json.loads(NOTEBOOK.read_text())['cells']
            if tag in cell.get('metadata', {}).get('tags', [])
        )

    def run_stage(self, tag, state):
        # Execute only tagged cells from the checked-in notebook.
        exec(self.stage_source(tag), state)  # noqa: S102

    def namespace(self, root):
        from unittest.mock import Mock
        return {
            'RUN_PREPARE_MATRIX_CALLERS': False,
            'RUN_MATRIX_DEVELOPMENT': False,
            'RUN_MATRIX_HELDOUT': False,
            'RUN_LONG_STRESS': False,
            'RUN_MATRIX_GRADING': False,
            'EXISTING_MATRIX_ROOT': None,
            'matrix_root': root / 'matrix',
            'matrix_callers': root / 'callers',
            'matrix_configs': [{'version': 'frozen-baseline', 'configured': True}],
            'matrix_voices': [{'voice_id': 'voice_frozen'}],
            'matrix_suite': {'cases': []},
            'matrix_flags': {'development': False, 'heldout': False, 'stress': False},
            'matrix_paths': [],
            'REPEATS': 2,
            'VALIDATION_CAPTURE_INDEX': 0,
            'write_json': Mock(),
            'benchmark': Mock(return_value=[]),
            'live_websocket_client': Mock(),
            'inspect_matrix_captures': Mock(),
        }

    def test_missing_client_leaves_matrix_destination_available_for_retry(self):
        for tag, flag in (
            ("matrix-development-run", "RUN_MATRIX_DEVELOPMENT"),
            ("matrix-validation-run", "RUN_MATRIX_HELDOUT"),
        ):
            with self.subTest(tag=tag), tempfile.TemporaryDirectory() as temporary:
                state = self.namespace(Path(temporary))
                state[flag] = True
                state["live_websocket_client"].side_effect = RuntimeError("missing client")
                with self.assertRaisesRegex(RuntimeError, "missing client"):
                    self.run_stage(tag, state)
                self.assertFalse(state["matrix_root"].exists())
                state["benchmark"].assert_not_called()

    def test_development_does_not_capture_validation_splits(self):
        from contextlib import redirect_stdout
        from io import StringIO
        with tempfile.TemporaryDirectory() as temporary:
            state = self.namespace(Path(temporary))
            # Even previously set validation flags cannot trigger calls in this stage.
            state.update(RUN_MATRIX_DEVELOPMENT=True, RUN_MATRIX_HELDOUT=True, RUN_LONG_STRESS=True)
            with redirect_stdout(StringIO()):
                self.run_stage('matrix-development-run', state)
            self.assertEqual(state['benchmark'].call_count, 1)
            self.assertEqual(state['benchmark'].call_args.kwargs['split'], 'development')
            self.assertIs(state['benchmark'].call_args.args[0], state['matrix_configs'])

    def test_validation_runs_only_explicitly_enabled_splits_and_preserves_development(self):
        from contextlib import redirect_stdout
        from io import StringIO
        for heldout, stress in [(False, False), (True, False), (False, True), (True, True)]:
            with self.subTest(heldout=heldout, stress=stress), tempfile.TemporaryDirectory() as temporary:
                state = self.namespace(Path(temporary))
                state.update(RUN_MATRIX_HELDOUT=heldout, RUN_LONG_STRESS=stress)
                original = state['matrix_root'] / 'development' / 'config-0' / 'case-repeat-0'
                state['matrix_paths'] = [original]
                def capture(configs, suite, callers, destination, **kwargs):
                    return [destination / 'config-0' / 'case-repeat-0']
                state['benchmark'].side_effect = capture
                with redirect_stdout(StringIO()):
                    self.run_stage('matrix-validation-run', state)
                expected = [split for split, enabled in [('heldout', heldout), ('stress', stress)] if enabled]
                self.assertEqual([call.kwargs['split'] for call in state['benchmark'].call_args_list], expected)
                self.assertIn(original, state['matrix_paths'])
                self.assertEqual(len(state['matrix_paths']), 1 + len(expected))
                for call in state['benchmark'].call_args_list:
                    self.assertIs(call.args[0], state['matrix_configs'])
                    self.assertIs(call.args[1], state['matrix_suite'])
                reviewed = state['inspect_matrix_captures'].call_args.args[0]
                self.assertNotIn(original, reviewed)
                self.assertFalse(state['inspect_matrix_captures'].call_args.kwargs['grade'])
