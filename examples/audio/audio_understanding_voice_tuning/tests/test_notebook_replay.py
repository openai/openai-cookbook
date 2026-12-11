"""Offline replay of the actual notebook cells; no API or saved user runs."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

NOTEBOOK = Path(__file__).resolve().parents[2] / 'audio_understanding_voice_tuning.ipynb'
CELLS = {c['id']: ''.join(c['source']) for c in json.loads(NOTEBOOK.read_text())['cells']}
# Find cells by their behavior so this also exercises the pre-fix notebook.
INSPECT = next(s for s in CELLS.values() if s.startswith('def inspect_matrix_captures'))
PLAYER = next(s for s in CELLS.values() if s.startswith('MATRIX_CAPTURE_INDEX ='))
VALIDATE = next(s for s in CELLS.values() if s.startswith('validation_flags ='))


def execute(source, state):
    with redirect_stdout(StringIO()) as output:
        exec(compile(source, str(NOTEBOOK), 'exec'), state)
    return output.getvalue()


class NotebookReplayTests(unittest.TestCase):
    def state(self, root, splits=('development', 'heldout', 'stress')):
        matrix = root / 'matrix'
        matrix.mkdir()
        configs = [{'version': f'candidate-{i}', 'configured': True} for i in range(6)]
        for split in splits:
            folder = matrix / split
            folder.mkdir()
            (folder / 'experiment.json').write_text(json.dumps({'configs': configs, 'suite_sha256': 'fixture'}))
            for i in range(6):
                for repeat in range(4):
                    run = folder / f'config-{i}' / f'case-repeat-{repeat}'
                    run.mkdir(parents=True)
                    (run / 'run.json').write_text(json.dumps({'status': 'captured_requires_review', 'turns': []}))
                    (run / 'assistant-full.wav').write_bytes(b'synthetic audio boundary')
        short = root / 'short'
        short.mkdir()
        def write_json(path, value):
            path.write_text(json.dumps(value))
        return dict(json=json, Path=Path, matrix_root=matrix,
            EXISTING_MATRIX_ROOT=matrix, RUN_PREPARE_MATRIX_CALLERS=False,
            RUN_MATRIX_DEVELOPMENT=False, RUN_MATRIX_HELDOUT=False, RUN_LONG_STRESS=False,
            RUN_MATRIX_GRADING=True, VALIDATION_CAPTURE_INDEX=0,
            matrix_flags=dict.fromkeys(('development', 'heldout', 'stress'), False),
            matrix_configs=configs, matrix_suite={}, digest=lambda _: 'fixture',
            evaluator_model='offline-stub', audio_judge_instructions='', rubric_config={},
            grade_conversation=Mock(), Audio=lambda **kwargs: None, display=lambda _: None,
            prepare_callers=Mock(side_effect=AssertionError('No paid caller generation')),
            benchmark=Mock(side_effect=AssertionError('No paid capture')),
            configs=configs, experiment_folder=short, run_paths=[short],
            RUBRIC_VERSION='fixture', matrix_baseline='candidate-0', matrix_reports={},
            write_json=write_json)

    def replay(self, state):
        execute(CELLS['59c4f6d6'], state)  # reopen saved experiment manifests
        execute(INSPECT, state)
        execute(PLAYER, state)  # step 7
        execute(VALIDATE, state)  # step 8

    def test_reopened_splits_are_graded_once(self):
        with TemporaryDirectory() as temp:
            state = self.state(Path(temp))
            self.replay(state)
            calls = Counter(c.args[0] for c in state['grade_conversation'].call_args_list)
            self.assertEqual(len(state['matrix_paths']), 72)
            self.assertEqual(len(calls), 72)
            self.assertEqual(set(calls.values()), {1})
            self.assertEqual(len(state['validation_paths']), 48)

    def test_partial_splits(self):
        for splits in [('heldout',), ('development',), ()]:
            with self.subTest(splits=splits), TemporaryDirectory() as temp:
                state = self.state(Path(temp), splits)
                self.replay(state)
                calls = [c.args[0] for c in state['grade_conversation'].call_args_list]
                self.assertEqual(len(calls), 24 * len(splits))
                self.assertEqual(len(calls), len(set(calls)))

    def test_existing_decisions_are_byte_identical_with_grading_off(self):
        with TemporaryDirectory() as temp:
            state = self.state(Path(temp))
            state['RUN_MATRIX_GRADING'] = False
            records = [state['experiment_folder'] / 'decision.json', state['matrix_root'] / 'decision.json']
            for i, path in enumerate(records):
                path.write_bytes((' {"status":"human-reviewed-%s", "notes":"Keep العربية"}  \n' % i).encode())
            before = [p.read_bytes() for p in records]
            self.replay(state)
            output = execute(CELLS['conversation-code-13'], state)
            self.assertEqual([p.read_bytes() for p in records], before)
            self.assertEqual(state['decision_record']['status'], 'human-reviewed-0')
            self.assertEqual(state['final_decision_record']['status'], 'human-reviewed-1')
            self.assertEqual(output.count('existing'), 2)
            state['grade_conversation'].assert_not_called()

    def test_missing_decisions_created_once(self):
        with TemporaryDirectory() as temp:
            state = self.state(Path(temp), ())
            state['matrix_paths'] = []
            output = execute(CELLS['conversation-code-13'], state)
            paths = [state['experiment_folder'] / 'decision.json', state['matrix_root'] / 'decision.json']
            before = [p.read_bytes() for p in paths]
            self.assertEqual(output.count('new'), 2)
            state['configs'][0]['version'] = 'later-config'
            output = execute(CELLS['conversation-code-13'], state)
            self.assertEqual([p.read_bytes() for p in paths], before)
            self.assertEqual(output.count('existing'), 2)

    def test_unrun_does_not_create_folders(self):
        with TemporaryDirectory() as temp:
            state = self.state(Path(temp), ())
            state.update(run_paths=[], matrix_paths=[], matrix_root=Path(temp) / 'not-created')
            execute(CELLS['conversation-code-13'], state)
            self.assertFalse(state['matrix_root'].exists())
            self.assertFalse((state['experiment_folder'] / 'decision.json').exists())


if __name__ == '__main__':
    unittest.main()
