"""Offline checks for persistent replay, capture faults and honest denominators."""
from base64 import b64encode, b64decode
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conversation_eval as c


def spec(i, language='en', switch=None):
    return {'id': f't{i}', 'expected_language': language, 'switch_from': switch,
            'expected_facts': [], 'backend_text': None, 'response_timeout_s': 15}


def grade(i, verdict='full_pass'):
    return {'turn_id': f't{i}', 'input_valid': 'yes', 'response_coverage': 'complete',
            'observed_language': 'en', 'checks': {k: verdict if k == 'language_consistency' else 'full_pass' for k in c.CHECKS},
            'quality': {k: 'full_pass' for k in c.QUALITY},
            'evidence': [{'criterion': k, 'heard_phrase': 'Example audible phrase',
                          'start_s': 0.1, 'end_s': 0.4, 'rationale': 'Fixture judgment for this criterion.'}
                         for k in c.CHECKS + c.QUALITY]}


def run(specs, reviewed=True):
    return {'status': 'captured_requires_review', 'case': {'id': 'case', 'turns': specs},
            'turns': [{'id': s['id'], 'review': 'complete' if reviewed else 'pending'} for s in specs]}


class MetricsTests(unittest.TestCase):
    def test_opposite_direction_regression_and_affected_calls_stay_visible(self):
        specs = [spec(1), spec(2, 'ar', 'en')]
        profile = {'regional_targets': {'ar': {'pronunciation': 'Configured pronunciation target'}}}
        baseline = c.scorecard([(run(specs), {'turns': [grade(1, 'fail'), grade(2)]}),
                                (run(specs), {'turns': [grade(1), grade(2)]})], rubric=profile)
        revised = c.scorecard([(run(specs), {'turns': [grade(1), grade(2, 'fail')]}),
                               (run(specs), {'turns': [grade(1, 'fail'), grade(2)]})], rubric=profile)
        self.assertEqual((baseline['conversations']['affected'], revised['conversations']['affected']), (1, 2))
        self.assertEqual((baseline['language_ar']['fail'], revised['language_ar']['fail']), (0, 1))
        self.assertEqual(revised['quality']['regional_pronunciation']['rated'], 1)
        self.assertEqual(revised['switch_to_ar']['planned'], 2)

    def test_language_rows_and_switches_are_derived_from_any_case_languages(self):
        specs = [spec(1, 'fr'), spec(2, 'ja', 'fr'), spec(3, 'fr', 'ja')]
        grades = [grade(i) for i in range(1, 4)]
        for row, language in zip(grades, ('fr', 'ja', 'fr'), strict=True):
            row['observed_language'] = language
        result = c.scorecard([(run(specs), {'turns': grades})])
        self.assertEqual((result['language_fr']['planned'], result['language_ja']['planned']), (2, 1))
        self.assertEqual((result['switch_to_fr']['planned'], result['switch_to_ja']['planned']), (1, 1))
        self.assertNotIn('language_ar', result)
        self.assertNotIn('language_en', result)
        self.assertIn('Language consistency: ja expected', dict(c.metric_rows(result)))
        observed = c.assessment_schema()['properties']['turns']['items']['properties']['observed_language']
        self.assertEqual(observed['type'], 'string')
        self.assertNotIn('enum', observed)

    def test_regional_checks_are_opt_in_and_scoped_by_the_profile(self):
        specs = [spec(1, 'fr'), spec(2, 'ja', 'fr'), spec(3, 'fr', 'ja')]
        records = [(run(specs), {'turns': [grade(i) for i in range(1, 4)]})]
        default = c.scorecard(records)
        for name in c.REGIONAL_TARGET_FIELDS:
            self.assertEqual(default['quality'][name]['planned_applicable'], 0)
        profile = {'regional_targets': {'fr': {'pronunciation': 'Configured French pronunciation',
                                               'variety': 'Configured French variety'}}}
        configured = c.scorecard(records, rubric=profile)
        self.assertEqual(configured['quality']['regional_pronunciation']['planned_applicable'], 2)
        self.assertEqual(configured['quality']['target_variety_fit']['planned_applicable'], 2)
        self.assertEqual(configured['quality']['regional_wording']['planned_applicable'], 0)
        self.assertEqual(configured['regional_targets'], profile['regional_targets'])
        self.assertNotEqual(default['rubric_sha256'], configured['rubric_sha256'])
        profile['regional_targets']['fr']['variety'] = 'Changed later'
        self.assertEqual(configured['regional_targets']['fr']['variety'], 'Configured French variety')

    def test_unrun_pending_and_invalid_inputs_are_unknown_not_pass(self):
        specs = [spec(1), spec(2, 'ar', 'en')]
        invalid = grade(2)
        invalid['input_valid'] = 'no'
        invalid_first = grade(1)
        invalid_first['input_valid'] = 'no'
        for record, assessment in [({'case': {'turns': specs}, 'turns': [], 'status': 'not_run'}, None),
                                   (run(specs, False), {'turns': [grade(1), grade(2)]}),
                                   (run(specs), {'turns': [invalid_first, invalid]})]:
            score = c.scorecard([(record, assessment)])
            self.assertEqual(score['language_all'], {'planned': 2, 'full_pass': 0, 'partial_pass': 0, 'fail': 0, 'unknown': 2,
                                                       'insufficient_evidence': 0, 'not_applicable': 0, 'unavailable': 2})
            self.assertEqual(score['conversations']['fully_assessable'], 0)
            self.assertEqual(score['quality']['naturalness']['rated'], 0)
            self.assertEqual(score['quality']['naturalness']['unavailable'], 2)

    def test_missing_turns_or_nonapplicable_required_checks_rejected(self):
        record = run([spec(1), spec(2, 'ar', 'en')])
        with self.assertRaises(ValueError):
            c.validate_assessment(record, {'turns': [grade(1)]})
        second = grade(2)
        second['checks']['wanted_switch'] = 'not_applicable'
        with self.assertRaises(ValueError):
            c.validate_assessment(record, {'turns': [grade(1), second]})

    def test_quality_categories_partition_applicable_turns_without_numeric_mean(self):
        specs = [spec(i, 'ar') for i in range(1, 9)]
        grades = [grade(i) for i in range(1, 8)]
        for row, label in zip(grades[:5], c.QUALITY_VERDICTS, strict=True):
            row['quality']['naturalness'] = label
        grades[5]['checks']['language_consistency'] = 'fail'
        record = run(specs)
        record['turns'][6]['review'] = 'pending'
        result = c.scorecard([(record, {'turns': grades + [grade(8)]})])
        value = result['quality']['naturalness']
        # Last turn meets target, one capture pending, and one language failure.
        self.assertEqual([value[k] for k in c.QUALITY_VERDICTS], [2, 1, 1, 1, 1])
        self.assertEqual((value['rated'], value['planned_applicable']), (4, 8))
        self.assertEqual((value['unavailable'], value['language_not_passed']), (1, 1))
        self.assertEqual(sum(value[k] for k in c.QUALITY_VERDICTS)
                         + value['unavailable'] + value['language_not_passed'], 8)
        self.assertNotIn('mean', value)
        rendered = dict(c.metric_rows(result))['Naturalness']
        self.assertIn('1 partial pass', rendered)
        self.assertIn('1 insufficient evidence', rendered)
        self.assertIn('1 not applicable', rendered)
        self.assertNotIn('/5', rendered)

    def test_first_turn_has_no_planned_speaker_comparison_without_reference(self):
        specs = [spec(1), spec(2)]
        result = c.scorecard([(run(specs), {'turns': [grade(1), grade(2)]})])
        self.assertEqual(result['quality']['speaker_consistency']['planned_applicable'], 1)
        self.assertEqual(result['quality']['speaker_consistency']['full_pass'], 1)

    def test_partial_language_pass_counts_as_affected_and_cannot_qualify_voice(self):
        specs = [spec(1)]
        row = grade(1, 'partial_pass')
        result = c.scorecard([(run(specs), {'turns': [row]})])
        self.assertEqual(result['conversations']['affected'], 1)
        self.assertEqual(result['language_all']['partial_pass'], 1)
        self.assertEqual(result['language_all']['full_pass'], 0)
        self.assertEqual(result['language_all']['unknown'], 0)
        self.assertEqual(result['quality']['naturalness']['full_pass'], 0)
        self.assertEqual(result['quality']['naturalness']['language_not_passed'], 1)

    def test_old_numeric_null_and_unsupported_labels_require_regrading(self):
        record = run([spec(1)])
        for label in (4, None, 'perfect_pass', 'meets_target', 'uncertain', 'pass'):
            row = grade(1)
            row['quality']['naturalness'] = label
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, 'Regrade'):
                c.scorecard([(record, {'turns': [row]})])
        self.assertEqual(c.assessment_schema()['properties']['turns']['items']['properties']
                         ['quality']['properties']['naturalness']['enum'], list(c.QUALITY_VERDICTS))

    def test_evidence_required_for_every_label_and_timestamps_for_issues(self):
        record = run([spec(1)])
        row = grade(1)
        row['quality']['naturalness'] = 'insufficient_evidence'
        row['evidence'] = [e for e in row['evidence'] if e['criterion'] != 'naturalness']
        with self.assertRaisesRegex(ValueError, 'Every check'):
            c.validate_assessment(record, {'turns': [row]})
        row = grade(1)
        row['quality']['naturalness'] = 'partial_pass'
        for evidence in row['evidence']:
            if evidence['criterion'] == 'naturalness':
                evidence.update(start_s=None, end_s=None)
        with self.assertRaisesRegex(ValueError, 'timestamp'):
            c.validate_assessment(record, {'turns': [row]})
        row = grade(1)
        row['evidence'][0]['rationale'] = ' '
        with self.assertRaisesRegex(ValueError, 'rationale'):
            c.validate_assessment(record, {'turns': [row]})

    def test_insufficient_check_evidence_is_separate_from_unavailable_capture(self):
        row = grade(1)
        row['checks']['language_consistency'] = 'insufficient_evidence'
        record = run([spec(1), spec(2)])
        result = c.scorecard([(record, {'turns': [row, grade(2)]})])
        self.assertEqual((result['language_all']['insufficient_evidence'],
                          result['language_all']['unavailable'], result['language_all']['full_pass']), (1, 0, 1))
        self.assertEqual(result['quality']['naturalness']['language_not_passed'], 1)

    def test_caller_integrity_and_approval_before_network(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            c.save_wav(root / 'caller.wav', b'\x00\x10' * 2400)
            suite = {'cases': [{'id': 'case', 'turns': [spec(1)]}]}
            item = {'case_id': 'case', 'turn_id': 't1', 'path': 'caller.wav',
                    'sha256': c.digest((root / 'caller.wav').read_bytes()), 'approved': False}
            manifest = {'suite_sha256': c.digest(suite), 'recordings': [item]}
            c.write_json(root / 'callers.json', manifest)
            with self.assertRaisesRegex(ValueError, 'Listen'):
                c.load_callers(suite, root)
            item['approved'] = True
            c.write_json(root / 'callers.json', manifest)
            self.assertEqual(len(c.load_callers(suite, root)), 1)
            c.save_wav(root / 'caller.wav', b'\x00\x20' * 2400)
            with self.assertRaisesRegex(ValueError, 'changed'):
                c.load_callers(suite, root)


class SavedScorecardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = {'model': 'eval', 'rubric': {}, 'instructions': 'Écoutez'}
        record = run([spec(1)])
        c.write_json(self.root / 'experiment.json', {
            'configs': [{'version': 'baseline'}],
            'suite': {'cases': [record['case']]},
            'schedule': [{'config_index': 0, 'case_id': 'case', 'repeat': 0}],
        })
        self.path = self.root / 'config-0' / 'case-repeat-0'
        self.path.mkdir(parents=True)
        c.write_json(self.path / 'run.json', record)

    def attempt(self, number, verdict='full_pass', **overrides):
        folder = self.path / f'assessment-{number}'
        folder.mkdir(exist_ok=True)
        request = {**self.settings, 'schema': c.assessment_schema(), **overrides}
        c.write_json(folder / 'request.json', request)
        c.write_json(folder / 'result.json', {'turns': [grade(1, verdict)]})
        return folder

    def counts(self):
        return c.saved_scorecards(self.root, **self.settings)['baseline']['language_all']

    def test_unreadable_pair_with_and_without_an_older_grade(self):
        for older in (False, True):
            if older:
                self.attempt(1, 'fail')
            for name in ('request.json', 'result.json'):
                for data in (None, b'{"truncated":', b'\xff'):
                    with self.subTest(older=older, name=name, data=data):
                        file = self.attempt(2) / name
                        if data is None:
                            file.unlink()
                        else:
                            file.write_bytes(data)
                        with self.assertWarnsRegex(RuntimeWarning, f'assessment-2.*{name}'):
                            counts = self.counts()
                        self.assertEqual(counts['planned'], 1)
                        self.assertEqual(counts['fail' if older else 'unknown'], 1)

    def test_io_error_does_not_discard_an_earlier_grade(self):
        self.attempt(1, 'fail')
        file = self.attempt(2) / 'result.json'
        file.unlink()
        file.mkdir()
        with self.assertWarnsRegex(RuntimeWarning, 'assessment-2.*result.json'):
            self.assertEqual(self.counts()['fail'], 1)

    def test_malformed_json_values_cannot_replace_a_valid_grade(self):
        self.attempt(1, 'fail')
        folder = self.attempt(2)
        row = grade(1)
        evidence = row['evidence']
        invalid = {
            'null': None, 'list': [], 'missing turns': {}, 'null turns': {'turns': None},
            'null row': {'turns': [None]}, 'wrong turn': {'turns': [grade(2)]},
        }
        for key in ('input_valid', 'response_coverage', 'observed_language'):
            invalid[f'missing {key}'] = {'turns': [{k: v for k, v in row.items() if k != key}]}
        for key, value in [('input_valid', True), ('response_coverage', 'bad'), ('observed_language', ''),
                           ('checks', None), ('quality', []), ('evidence', None), ('evidence', [None])]:
            invalid[f'{key}={value}'] = {'turns': [{**row, key: value}]}
        for key, value in [('rationale', None), ('heard_phrase', 3), ('start_s', False),
                           ('end_s', 'later'), ('end_s', float('inf'))]:
            items = [{**evidence[0], key: value}, *evidence[1:]]
            invalid[f'{key}={value}'] = {'turns': [dict(row, evidence=items)]}
        for fault, result in invalid.items():
            with self.subTest(fault=fault):
                c.write_json(folder / 'result.json', result)
                with self.assertWarnsRegex(RuntimeWarning, 'assessment-2.*result.json'):
                    self.assertEqual(self.counts()['fail'], 1)

    def test_invalid_request_does_not_stop_the_search(self):
        self.attempt(1, 'fail')
        folder = self.attempt(2)
        bad_model = {**self.settings, 'schema': c.assessment_schema(), 'model': []}
        for request in (None, [], self.settings, bad_model):
            with self.subTest(request=request):
                c.write_json(folder / 'request.json', request)
                with self.assertWarnsRegex(RuntimeWarning, 'assessment-2.*request.json'):
                    self.assertEqual(self.counts()['fail'], 1)

    def test_multiple_broken_attempts_warn_without_exposing_contents(self):
        (self.attempt(1) / 'request.json').unlink()
        (self.attempt(2) / 'result.json').write_text('private transcript', encoding='utf-8')
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter('always')
            self.assertEqual(self.counts()['unknown'], 1)
        self.assertEqual(len(seen), 2)
        for warning, attempt in zip(seen, ('assessment-2', 'assessment-1'), strict=True):
            self.assertIn(attempt, str(warning.message))
            self.assertNotIn('private transcript', str(warning.message))
            self.assertNotIn(self.settings['instructions'], str(warning.message))

    def test_corrupt_run_or_schedule_still_fails(self):
        for file in (self.path / 'run.json', self.root / 'experiment.json'):
            with self.subTest(file=file.name):
                original = file.read_bytes()
                file.write_bytes(b'{')
                with self.assertRaises(json.JSONDecodeError):
                    self.counts()
                file.write_bytes(original)

    def test_newest_matching_grade_wins_without_reading_unrelated_results(self):
        self.attempt(1, 'fail')
        self.attempt(2, 'partial_pass')
        self.attempt(3, model='other')
        self.attempt(4, rubric={'version': 1})
        self.attempt(5, instructions='Different')
        self.attempt(6, schema={**c.assessment_schema(), 'additionalProperties': 0})
        (self.attempt(7, model='other') / 'result.json').unlink()
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            self.assertEqual(self.counts()['partial_pass'], 1)

    def test_valid_uncertainty_takes_precedence_over_an_older_pass(self):
        self.attempt(1)
        folder = self.attempt(2)
        row = dict(grade(1), response_coverage='uncertain')
        c.write_json(folder / 'result.json', {'turns': [row]})
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            self.assertEqual(self.counts()['unknown'], 1)


class PersistenceTests(unittest.TestCase):
    def test_saved_schedule_keeps_missing_runs_and_rejects_stale_grader(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            specs = [spec(1)]
            experiment = {"configs": [{"version": "baseline"}],
                          "suite": {"cases": [{"id": "case", "turns": specs}]},
                          "schedule": [{"config_index": 0, "case_id": "case", "repeat": 0},
                                       {"config_index": 0, "case_id": "case", "repeat": 1}]}
            c.write_json(root / 'experiment.json', experiment)
            path = root / 'config-0' / 'case-repeat-0'
            target = path / 'assessment-test'
            target.mkdir(parents=True)
            c.write_json(path / 'run.json', run(specs))
            c.write_json(target / 'request.json', {"model": "old-evaluator", "rubric": {},
                                                  "instructions": "Listen", "schema": c.assessment_schema()})
            c.write_json(target / 'result.json', {"turns": [grade(1)]})
            result = c.saved_scorecards(root, model='new-evaluator', rubric={}, instructions='Listen')['baseline']
            self.assertEqual(result['language_all']['planned'], 2)
            self.assertEqual(result['language_all']['unknown'], 2)

    def test_old_schema_is_not_reused_even_when_model_and_instructions_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            specs = [spec(1)]
            c.write_json(root / 'experiment.json', {
                'configs': [{'version': 'baseline'}],
                'suite': {'cases': [{'id': 'case', 'turns': specs}]},
                'schedule': [{'config_index': 0, 'case_id': 'case', 'repeat': 0}],
            })
            path = root / 'config-0' / 'case-repeat-0'
            target = path / 'assessment-old'
            target.mkdir(parents=True)
            c.write_json(path / 'run.json', run(specs))
            schema = c.assessment_schema()
            schema['properties']['turns']['items']['properties']['quality']['properties']['naturalness'] = {
                'type': ['integer', 'null'], 'minimum': 1, 'maximum': 5,
            }
            c.write_json(target / 'request.json', {'model': 'eval', 'rubric': {},
                                                  'instructions': 'Listen', 'schema': schema})
            c.write_json(target / 'result.json', {'turns': [grade(1)]})
            result = c.saved_scorecards(root, model='eval', rubric={}, instructions='Listen')['baseline']
            self.assertEqual(result['language_all']['unavailable'], 1)
            self.assertEqual(result['quality']['naturalness']['rated'], 0)

    def test_saved_scorecards_apply_the_recorded_target_profile(self):
        profile = {'regional_targets': {'fr': {'pronunciation': 'French pronunciation target'}}}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            specs = [spec(1, 'fr')]
            c.write_json(root / 'experiment.json', {
                'configs': [{'version': 'baseline'}],
                'suite': {'cases': [{'id': 'case', 'turns': specs}]},
                'schedule': [{'config_index': 0, 'case_id': 'case', 'repeat': 0}],
            })
            path = root / 'config-0' / 'case-repeat-0'
            target = path / 'assessment-current'
            target.mkdir(parents=True)
            c.write_json(path / 'run.json', run(specs))
            c.write_json(target / 'request.json', {'model': 'eval', 'rubric': profile,
                                                  'instructions': 'Listen', 'schema': c.assessment_schema()})
            row = grade(1)
            row['observed_language'] = 'fr'
            c.write_json(target / 'result.json', {'turns': [row]})
            score = c.saved_scorecards(root, model='eval', rubric=profile, instructions='Listen')['baseline']
            self.assertEqual(score['quality']['regional_pronunciation']['planned_applicable'], 1)
            self.assertEqual(score['quality']['regional_pronunciation']['full_pass'], 1)
            self.assertEqual(score['rubric_sha256'], c.digest(profile))

    def test_contextual_grader_withholds_generation_prompt_and_caller_script(self):
        specs = [spec(1)]
        specs[0]['caller_text'] = 'SCRIPT_MUST_NOT_REACH_JUDGE'
        specs[0]['expected_facts'] = ['Price: 129 AED']
        record = run(specs)
        record['config'] = {'system_prompt': 'SECRET_GENERATION_PROMPT'}
        record['turns'][0].update(backend_deliveries=[{'text': 'Price: 129 AED'}],
                                  backend_expected_but_not_delivered=False)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            c.write_json(root / 'run.json', record)
            for role in ('caller', 'assistant'):
                c.save_wav(root / ('t1-' + role + '.wav'), b'\x00\x10' * 2400)
            result = {'turns': [grade(1)]}
            with patch.object(c, 'assess', return_value=result) as evaluate:
                c.grade_conversation(root, instructions='Listen', rubric={}, model='eval')
            task = evaluate.call_args.kwargs['task']
            self.assertIn('Price: 129 AED', task)
            self.assertNotIn('SCRIPT_MUST_NOT_REACH_JUDGE', task)
            self.assertNotIn('SECRET_GENERATION_PROMPT', task)
            self.assertEqual(len(evaluate.call_args.args[0]), 2)
            self.assertEqual(len(list(root.glob('assessment-*/result.json'))), 1)

    def test_failed_capture_keeps_full_audio_and_exact_config(self):
        config = {"model": "gpt-live-1", "voice_id": "voice_example", "system_prompt": "Exact prompt"}
        def fail(ws, timeout, record, callers, destination, output, log):
            output.extend(b'\x00\x10' * 2400)
            raise c.CaptureError("Late speech in the final guard.")
        from unittest.mock import MagicMock
        module = MagicMock()
        module.WebSocketTimeoutException = TimeoutError
        with tempfile.TemporaryDirectory() as temporary, patch.dict(sys.modules, {"websocket": module}), patch.object(
            c, '_key', return_value='test'
        ), patch.object(c, '_replay', side_effect=fail):
            folder = Path(temporary) / 'failed'
            c.replay_conversation(config, {'id': 'case', 'turns': [spec(1)]}, {}, folder)
            saved = json.loads((folder / 'run.json').read_text(encoding="utf-8"))
            self.assertEqual(saved['status'], 'incomplete')
            self.assertEqual(saved['config'], config)
            self.assertIn('Late speech', saved['capture_failure'])
            with wave.open(str(folder / 'assistant-full.wav')) as reader:
                self.assertEqual(reader.getnframes(), 2400)

    def test_human_unknown_is_not_agreement(self):
        auto = {'turns': [grade(1)]}
        human = {'turns': [{'turn_id': 't1', 'checks': {'language_consistency': 'fail', 'interaction': 'uncertain'}}]}
        result = c.calibration_summary(auto, human)
        self.assertEqual((result['compared'], result['agree']), (1, 0))
        self.assertEqual(result['disagreements'][0]['criterion'], 'language_consistency')

    def test_quality_calibration_excludes_unknowns_and_keeps_disagreements(self):
        auto = {'turns': [grade(1)]}
        human = {'turns': [{'turn_id': 't1', 'checks': {},
                            'quality': {'naturalness': 'partial_pass',
                                        'regional_wording': 'insufficient_evidence',
                                        'target_variety_fit': 'not_applicable',
                                        'audio_cleanliness': 'full_pass'}}]}
        result = c.calibration_summary(auto, human)
        self.assertEqual((result['quality']['compared'], result['quality']['agree']), (2, 1))
        self.assertEqual(result['quality']['disagreements'][0]['criterion'], 'naturalness')


class Socket:
    """Event-driven fake clock. No provider or audio generation calls."""
    def __init__(self, session, *, premature=False, late=False):
        self.now = 0.
        self.timeout = .1
        self.sent = []
        self.events = [{'type': 'session.started', 'session': session}]
        self.premature, self.late = premature, late
        self.last_voiced = -10.
        self.delegation = 0

    def settimeout(self, value):
        self.timeout = value

    def send(self, raw):
        event = json.loads(raw)
        self.sent.append(event)
        if event['type'] == 'session.input_audio.append':
            pcm = b64decode(event['audio'])
            if c._audible(pcm):
                self.delegation += 1
                self.last_voiced = self.now
                self.events.extend([
                    {'type': 'session.delegation.created', 'delegation': {'id': f'd{self.delegation}', 'target': 'client'}},
                    {'type': 'session.output_audio.delta', 'delta': b64encode(b'\x00\x10' * 2400).decode()},
                    {'type': 'session.output_transcript.delta', 'delta': f'Answer {self.delegation}'},
                ])
                if self.premature:
                    self.events.append({'type': 'session.closed', 'reason': 'close_requested'})
            if not c._audible(pcm):
                self.events.append({'type': 'session.output_audio.delta', 'delta': b64encode(bytes(4800)).decode()})
            if self.late and self.now - self.last_voiced >= 9:
                self.events.append({'type': 'session.output_audio.delta', 'delta': b64encode(b'\x00\x10' * 2400).decode()})
        elif event['type'] == 'session.commentary.append':
            self.events.append({'type': 'session.commentary.appended', 'client_event_id': event['event_id']})
        elif event['type'] == 'session.close':
            self.events.append({'type': 'session.closed', 'reason': 'close_requested'})

    def recv(self):
        if self.events:
            return json.dumps(self.events.pop(0))
        self.now += self.timeout
        raise TimeoutError


class ReplayTests(unittest.TestCase):
    def invoke(self, sock, record, folder, caller):
        with patch.object(c.time, 'monotonic', side_effect=lambda: sock.now):
            c._replay(sock, TimeoutError, record,
                      {('case', s['id']): caller for s in record['case']['turns']},
                      folder, bytearray(), lambda *args: None)

    def test_multiple_turns_share_session_and_correct_delegation_ids(self):
        config = {'model': 'gpt-live-1', 'voice_id': 'voice_example', 'system_prompt': 'Test'}
        session = c.session_config(config)
        specs = [spec(1), spec(2, 'ar', 'en')]
        specs[0]['backend_text'] = 'Price: 129 AED.'
        record = {'session': session, 'case': {'id': 'case', 'turns': specs}, 'turns': []}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            c.save_wav(folder / 'source.wav', b'\x00\x10' * 2400)
            caller = (folder / 'source.wav').read_bytes()
            sock = Socket(session)
            self.invoke(sock, record, folder, caller)
            kinds = [e['type'] for e in sock.sent]
            self.assertEqual(kinds.count('session.start'), 1)
            self.assertEqual(kinds.count('session.close'), 1)
            self.assertNotIn('session.instructions.append', kinds)
            updates = [e for e in sock.sent if e['type'] == 'session.commentary.append']
            self.assertEqual([e['delegation_id'] for e in updates], ['d1', 'd2'])
            self.assertEqual(updates[0]['content'], 'Price: 129 AED.')
            self.assertEqual(record['status'], 'captured_requires_review')
            self.assertTrue(all(t['review'] == 'pending' for t in record['turns']))
            self.assertEqual(record['turns'][1]['output_start_sample'], record['turns'][0]['output_end_sample'])
            self.assertTrue((folder / 't2-assistant.wav').exists())

    def test_silence_is_retained_for_review_but_partial_speech_still_times_out(self):
        session = c.session_config({'model': 'gpt-live-1.1', 'voice_id': 'marin', 'system_prompt': 'Test'})

        class QuietSocket(Socket):
            mode = 'silence'
            def send(self, raw):
                event = json.loads(raw)
                if event['type'] != 'session.input_audio.append':
                    return super().send(raw)
                self.sent.append(event)
                if self.mode == 'speech' and self.now > 10:
                    pcm = b'\x00\x10' * 2400
                else:
                    pcm = bytes(4800)
                self.events.append({'type': 'session.output_audio.delta', 'delta': b64encode(pcm).decode()})

        for mode in ('silence', 'speech'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                folder = Path(temporary)
                c.save_wav(folder / 'source.wav', b'\x00\x10' * 2400)
                record = {'session': session, 'case': {'id': 'case', 'turns': [spec(1), spec(2)]}, 'turns': []}
                sock = QuietSocket(session)
                sock.mode = mode
                if mode == 'speech':
                    with self.assertRaises(c.CaptureTimeout):
                        self.invoke(sock, record, folder, (folder / 'source.wav').read_bytes())
                    self.assertEqual(len(record['turns']), 1)
                    self.assertEqual(record['turns'][0]['capture_status'], 'incomplete')
                else:
                    self.invoke(sock, record, folder, (folder / 'source.wav').read_bytes())
                    self.assertEqual(record['status'], 'captured_requires_review')
                    self.assertEqual(len(record['turns']), 2)
                    self.assertTrue(all(t['capture_status'] == 'no_response_requires_review' for t in record['turns']))
                    self.assertTrue(all(t['review'] == 'pending' for t in record['turns']))
                    self.assertGreaterEqual(sock.now, 30)

    def test_early_close_or_late_tail_cannot_qualify_capture(self):
        session = c.session_config({'model': 'gpt-live-1', 'voice_id': 'marin', 'system_prompt': 'Test'})
        for settings in ({'premature': True}, {'late': True}):
            record = {'session': session, 'case': {'id': 'case', 'turns': [spec(1)]}, 'turns': []}
            with self.subTest(settings=settings), tempfile.TemporaryDirectory() as temporary:
                folder = Path(temporary)
                c.save_wav(folder / 'source.wav', b'\x00\x10' * 2400)
                with self.assertRaises(RuntimeError):
                    self.invoke(Socket(session, **settings), record, folder, (folder / 'source.wav').read_bytes())
                self.assertNotEqual(record.get('status'), 'captured_requires_review')


if __name__ == '__main__':
    unittest.main()
