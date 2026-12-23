"""Offline checks for matched comparisons, provenance and late-call denominators."""
from copy import deepcopy
import csv
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comparison as matrix
import conversation_eval as c
from test_conversation_eval import Socket, grade, run, spec


def configs(model="gpt-live-1.1"):
    return matrix.voice_prompt_matrix([
        {'key': 'stock', 'kind': 'stock', 'voice_id': 'marin'},
        {'key': 'custom', 'kind': 'custom', 'voice_id': 'voice_saved',
         'creation_description': 'EXACT_DESCRIPTION', 'script_hint': 'EXACT_SCRIPT_HINT',
         'script_hint_status': 'recorded', 'creation_parameters': {'prompt': 'EXACT_DESCRIPTION'}},
    ], [{'key': 'baseline', 'system_prompt': 'ORIGINAL_BEHAVIOR'},
        {'key': 'revised', 'system_prompt': 'REVISED_BEHAVIOR'}], model=model)


class MatrixTests(unittest.TestCase):
    def test_selected_model_reaches_every_configuration_and_session(self):
        for model in ('gpt-live-1.1', 'another-selected-model'):
            with self.subTest(model=model):
                rows = configs(model=model)
                self.assertEqual({row['model'] for row in rows}, {model})
                self.assertEqual({c.session_config(row)['model'] for row in rows}, {model})

    def test_comparison_requires_an_explicit_nonempty_model(self):
        for model in (None, '', '  '):
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, 'Supply one model'):
                configs(model=model)

    def test_voice_is_fixed_across_prompts_and_creation_inputs_are_separate(self):
        rows = configs()
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]['voice_id'], rows[1]['voice_id'])
        self.assertEqual(rows[2]['voice_id'], rows[3]['voice_id'])
        self.assertEqual(rows[0]['behavior_prompt_sha256'], rows[2]['behavior_prompt_sha256'])
        self.assertEqual(rows[2]['prompt_to_voice_script_hint'], 'EXACT_SCRIPT_HINT')
        self.assertNotIn('EXACT_SCRIPT_HINT', rows[2]['system_prompt'])
        self.assertIn('EXACT_DESCRIPTION', rows[2]['system_prompt'])
        rows[2]['voice_creation_parameters']['prompt'] = 'mutated'
        self.assertEqual(rows[3]['voice_creation_parameters']['prompt'], 'EXACT_DESCRIPTION')

    def test_missing_custom_voice_remains_in_plan_and_blocks_before_calls(self):
        rows = matrix.voice_prompt_matrix([
            {'key': 'custom', 'kind': 'custom', 'voice_id': None, 'creation_description': None},
        ], [{'key': 'baseline', 'system_prompt': 'Behavior'}], model='gpt-live-1.1')
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]['configured'])
        with patch.object(c, 'load_callers') as load, patch.object(c, 'replay_conversation') as replay:
            with self.assertRaisesRegex(ValueError, 'Configure every'):
                c.benchmark(rows, {}, 'unused', 'unused')
        load.assert_not_called()
        replay.assert_not_called()

    def test_hint_provenance_cannot_claim_omitted_when_text_is_present(self):
        with self.assertRaisesRegex(ValueError, 'marked recorded'):
            matrix.voice_prompt_matrix([
                {'key': 'custom', 'kind': 'custom', 'voice_id': 'voice_x',
                 'creation_description': 'Description', 'script_hint': 'Hint', 'script_hint_status': 'not_used'},
            ], [{'key': 'baseline', 'system_prompt': 'Behavior'}], model='gpt-live-1.1')

    def test_long_fixture_has_two_persistent_25_turn_cases_and_late_switches(self):
        suite = json.loads((Path(c.__file__).parent / 'fixtures/long_conversation_suite.json').read_text())
        self.assertEqual(len(suite['cases']), 2)
        for case in suite['cases']:
            self.assertEqual(len(case['turns']), 25)
            self.assertEqual(len({t['id'] for t in case['turns']}), 25)
            self.assertEqual([t['id'] for t in case['turns'] if t['phase'] == 'late'],
                             ['t21', 't22', 't23', 't24', 't25'])
            self.assertEqual({t['expected_language'] for t in case['turns'] if t['switch_from']}, {'en', 'ar'})
            self.assertTrue(any(t['backend_delay_s'] >= 8 for t in case['turns'] if t['phase'] == 'late'))
            previous = None
            for turn in case['turns']:
                self.assertEqual(turn['switch_from'], previous if previous and previous != turn['expected_language'] else None)
                previous = turn['expected_language']

    def test_25_turn_replay_keeps_one_session_and_all_turn_captures(self):
        session = c.session_config({'model': 'gpt-live-1', 'voice_id': 'marin', 'system_prompt': 'Behavior'})
        specs = [spec(i) for i in range(1, 26)]
        record = {'session': session, 'case': {'id': 'long', 'turns': specs}, 'turns': []}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            c.save_wav(folder / 'source.wav', b'\x00\x10' * 2400)
            caller = (folder / 'source.wav').read_bytes()
            sock = Socket(session)
            with patch.object(c.time, 'monotonic', side_effect=lambda: sock.now):
                c._replay(sock, TimeoutError, record, {('long', s['id']): caller for s in specs},
                          folder, bytearray(), lambda *args: None)
            events = [e['type'] for e in sock.sent]
            self.assertEqual((events.count('session.start'), events.count('session.close')), (1, 1))
            self.assertEqual(len(record['turns']), 25)
            self.assertEqual(record['status'], 'captured_requires_review')
            self.assertTrue((folder / 't25-assistant.wav').exists())

    def test_late_view_preserves_original_turn_indexes_and_is_not_new_trials(self):
        specs = [dict(spec(i, 'ar'), phase='late' if i >= 21 else 'early') for i in range(1, 26)]
        grades = [grade(i) for i in range(1, 26)]
        grades[-1]['checks']['language_consistency'] = 'partial_pass'
        records = [(run(specs), {'turns': grades})]
        full, late = c.scorecard(records), c.scorecard(records, phase='late')
        self.assertEqual((full['language_all']['planned'], late['language_all']['planned']), (25, 5))
        self.assertEqual(late['language_ar']['partial_pass'], 1)
        self.assertEqual(late['quality']['speaker_consistency']['planned_applicable'], 5)
        self.assertEqual(late['conversations']['planned'], 1)


class ReportTests(unittest.TestCase):
    def scores(self):
        specs = [spec(1), spec(2, 'ar', 'en')]
        return {row['version']: c.scorecard([(run(specs), {'turns': [grade(1), grade(2)]})]) for row in configs()}

    def test_complete_comparison_keeps_baseline_and_all_metrics_and_exports(self):
        scores = self.scores()
        report = matrix.comparison_report(configs()[::-1], scores, baseline_version='stock__baseline', split='stress')
        self.assertEqual(report['columns'][0], 'stock__baseline')
        values = {row['metric']: row['values'] for row in report['rows']}
        self.assertIn('Regional pronunciation', values)
        self.assertIn('Regional wording', values)
        self.assertIn('Target variety fit', values)
        self.assertIn('+0', values['Language error difference vs baseline']['custom__revised'])
        self.assertIn('human and held-out', values['Rubric gate']['custom__revised'])
        exported = list(csv.reader(StringIO(matrix.comparison_csv(report))))
        self.assertEqual(exported[0], ['Metric', *report['columns']])
        self.assertEqual(len(exported), len(report['rows']) + 1)

    def test_unknowns_never_become_zero_error_improvement_or_a_winner(self):
        scores = self.scores()
        scores['custom__revised'] = c.scorecard([({'case': {'turns': [spec(1), spec(2, 'ar', 'en')]},
                                                    'turns': [], 'status': 'not_run'}, None)])
        report = matrix.comparison_report(configs(), scores, baseline_version='stock__baseline', split='stress')
        values = {row['metric']: row['values'] for row in report['rows']}
        self.assertIn('Unavailable', values['Language error difference vs baseline']['custom__revised'])
        self.assertEqual(values['Rubric gate']['custom__revised'], 'No fully reviewed conversation')
        self.assertEqual(len(report['columns']), 4)

    def test_partial_language_tail_blocks_gate_and_counts_against_baseline(self):
        scores = self.scores()
        row = grade(2, 'partial_pass')
        scores['custom__revised'] = c.scorecard([(run([spec(1), spec(2, 'ar', 'en')]),
                                                     {'turns': [grade(1), row]})])
        report = matrix.comparison_report(configs(), scores, baseline_version='stock__baseline', split='stress')
        values = {row['metric']: row['values'] for row in report['rows']}
        self.assertIn('+1', values['Language error difference vs baseline']['custom__revised'])
        self.assertEqual(values['Rubric gate']['custom__revised'], 'Needs fixing')

    def test_different_rubric_versions_cannot_be_combined(self):
        scores = self.scores()
        scores['custom__revised']['rubric_version'] = 'old-judge'
        with self.assertRaisesRegex(ValueError, 'different rubric'):
            matrix.comparison_report(configs(), scores, baseline_version='stock__baseline', split='stress')

    def test_different_application_profiles_cannot_be_combined(self):
        scores = self.scores()
        scores['custom__revised']['rubric_sha256'] = 'another-application-profile'
        with self.assertRaisesRegex(ValueError, 'different application profiles'):
            matrix.comparison_report(configs(), scores, baseline_version='stock__baseline', split='stress')

    def test_configured_regional_shortfall_prevents_a_full_quality_gate(self):
        profile = {'regional_targets': {'fr': {'pronunciation': 'Configured French target'}}}
        specs = [spec(1, 'fr'), spec(2, 'fr')]
        scores = {config['version']: c.scorecard([(run(specs), {'turns': [grade(1), grade(2)]})], rubric=profile)
                  for config in configs()}
        candidate = grade(2)
        candidate['quality']['regional_pronunciation'] = 'partial_pass'
        scores['custom__revised'] = c.scorecard([(run(specs), {'turns': [grade(1), candidate]})], rubric=profile)
        report = matrix.comparison_report(configs(), scores, baseline_version='stock__baseline', split='stress')
        values = {row['metric']: row['values'] for row in report['rows']}
        self.assertEqual(values['Rubric gate']['custom__revised'], 'Needs review / more evidence')
        self.assertIn('1 partial pass', values['Regional pronunciation']['custom__revised'])
