"""Build a saved-voice × behavioral-prompt matrix and honest comparison tables.

No voice creation, capture or grading runs on import. Supply scores from the same
matched experiment and rubric. Historical listening scores are not convertible.
"""
from copy import deepcopy
import csv
from html import escape
from io import StringIO

from conversation_eval import digest, metric_rows


def voice_prompt_matrix(voices, prompts, *, model):
    """Keep each saved voice fixed across prompts, preserving creation provenance.

    The caller selects one model shared by every configuration.
    A missing custom ID/description stays as an unconfigured row in offline plans.
    benchmark() rejects the whole incomplete matrix before any API work.
    script_hint belongs to voice creation and is never added to runtime instructions.
    """
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Supply one model for every configuration in this comparison.")
    for group in (voices, prompts):
        if not group or len({item['key'] for item in group}) != len(group):
            raise ValueError("Provide nonempty, uniquely named voices and prompts.")
    configs = []
    for voice in voices:
        kind, voice_id = voice['kind'], voice.get('voice_id')
        if kind not in ('stock', 'custom'):
            raise ValueError("Voice kind must be stock or custom.")
        description, hint = voice.get('creation_description'), voice.get('script_hint')
        hint_status = voice.get('script_hint_status', 'unknown' if kind == 'custom' else 'not_applicable')
        if hint_status not in ('recorded', 'not_used', 'unknown', 'not_applicable'):
            raise ValueError("Record whether the creation script hint was used, omitted or is unknown.")
        if hint_status == 'recorded' and (not isinstance(hint, str) or not hint.strip()):
            raise ValueError("A recorded script hint needs its exact text.")
        if hint_status != 'recorded' and hint is not None:
            raise ValueError("A supplied script hint must be marked recorded.")
        if kind == 'stock' and (description is not None or hint is not None or hint_status != 'not_applicable'):
            raise ValueError("Stock voices have no prompt-to-voice creation inputs.")
        if kind == 'custom' and hint_status == 'not_applicable':
            raise ValueError("For a custom voice, distinguish no hint used from unknown provenance.")
        configured = bool(isinstance(voice_id, str) and voice_id.strip()
                          and (voice_id.startswith('voice_') if kind == 'custom' else not voice_id.startswith('voice_'))
                          and (kind == 'stock' or isinstance(description, str) and description.strip()))
        for prompt in prompts:
            behavior = prompt['system_prompt']
            if not isinstance(behavior, str) or not behavior.strip():
                raise ValueError("Each prompt needs exact behavioral instructions.")
            style = '\n\nVoice description:\n' + description if description else ''
            configs.append({
                'version': voice['key'] + '__' + prompt['key'], 'model': model,
                'voice_key': voice['key'], 'voice_kind': kind, 'voice_id': voice_id,
                'voice_draw_id': (voice.get('draw_id') or voice_id) if kind == 'custom' else None,
                'prompt_version': prompt['key'], 'behavior_system_prompt': behavior,
                'behavior_prompt_sha256': digest(behavior), 'system_prompt': behavior + style,
                'prompt_to_voice_prompt': description,
                'prompt_to_voice_script_hint': hint, 'script_hint_status': hint_status,
                'voice_creation_parameters': deepcopy(voice.get('creation_parameters')),
                'configured': configured,
                'backend': 'fixed client-delegation fixtures; no reasoning model',
            })
    return configs


def _gate(score):
    checks = [score[key] for key in score if key in ('language_all', 'backend_fidelity', 'interaction') or key.startswith('switch_to_')]
    quality = list(score['quality'].values())
    if any(c['partial_pass'] or c['fail'] for c in checks) or any(q['fail'] for q in quality):
        return 'Needs fixing'
    if score['conversations']['fully_assessable'] == 0:
        return 'No fully reviewed conversation'
    if (score['conversations']['fully_assessable'] != score['conversations']['planned']
            or any(c['unknown'] for c in checks)
            or any(q['partial_pass'] or q['insufficient_evidence'] or q['not_applicable']
                   or q['unavailable'] or q['language_not_passed'] for q in quality)):
        return 'Needs review / more evidence'
    return 'Rubric gate met; human and held-out review still required'


def comparison_report(configs, scores, *, baseline_version, split, phase='all'):
    """Metrics as rows, configurations as columns. Keep splits/phases separate.

    Only compute a baseline error delta when every planned response in both
    columns has a reviewed categorical language verdict and denominators match.
    This is an observed matched-suite comparison, not statistical significance.
    """
    if not configs or len({c['version'] for c in configs}) != len(configs):
        raise ValueError("Comparison configurations must be nonempty and unique.")
    if set(scores) != {c['version'] for c in configs}:
        raise ValueError("Every planned candidate, including unrun rows, needs a scorecard.")
    if baseline_version not in scores:
        raise ValueError("The named baseline is missing.")
    if len({s['rubric_version'] for s in scores.values()}) != 1:
        raise ValueError("Never compare different rubric versions.")
    if len({s['rubric_sha256'] for s in scores.values()}) != 1:
        raise ValueError('Never compare different application profiles or rubric settings.')
    ordered = sorted(configs, key=lambda c: c['version'] != baseline_version)
    columns = [c['version'] for c in ordered]
    metadata = [
        ('Role', lambda c: 'Baseline' if c['version'] == baseline_version else 'Candidate'),
        ('Model', lambda c: c['model']),
        ('Voice', lambda c: f"{c['voice_kind']}: {c['voice_id'] or 'not configured'}"),
        ('Behavioral prompt', lambda c: c['prompt_version']),
        ('Behavioral prompt SHA256', lambda c: c['behavior_prompt_sha256']),
        ('Creation prompt', lambda c: c['prompt_to_voice_prompt'] or 'Not applicable / not configured'),
        ('Creation script hint', lambda c: c['prompt_to_voice_script_hint'] or c['script_hint_status']),
        ('Creation draw ID', lambda c: 'Not applicable' if c['voice_kind'] == 'stock' else c['voice_draw_id'] or 'Not configured'),
    ]
    rows = [{'metric': name, 'values': {c['version']: getter(c) for c in ordered}} for name, getter in metadata]
    metrics = {name: dict(metric_rows(scores[name])) for name in columns}
    for metric in metrics[columns[0]]:
        rows.append({'metric': metric, 'values': {name: metrics[name][metric] for name in columns}})
    base = scores[baseline_version]['language_all']
    deltas = {}
    for name in columns:
        candidate = scores[name]['language_all']
        if (base['planned'] and base['planned'] == candidate['planned']
                and not base['unknown'] and not candidate['unknown']):
            delta = candidate['fail'] + candidate['partial_pass'] - base['fail'] - base['partial_pass']
            deltas[name] = f'{delta:+d} wrong-language responses vs baseline (lower is better)'
        else:
            deltas[name] = 'Unavailable: incomplete or unmatched language coverage'
    rows.extend([
        {'metric': 'Language error difference vs baseline', 'values': deltas},
        {'metric': 'Rubric gate', 'values': {c['version']: _gate(scores[c['version']]) if c['configured']
                                         else 'Voice not configured; not run' for c in ordered}},
    ])
    return {'split': split, 'phase': phase, 'baseline': baseline_version,
            'rubric_version': scores[baseline_version]['rubric_version'],
            'rubric_sha256': scores[baseline_version]['rubric_sha256'],
            'regional_targets': scores[baseline_version]['regional_targets'], 'columns': columns,
            'configurations': deepcopy(ordered), 'scores': deepcopy(scores), 'rows': rows,
            'notes': 'F/P/F counts are Full pass / Partial pass / Fail. Missing evidence is not a pass. '
                     'Different saved voice draws compare complete configurations, not hint-only causality.'}


def comparison_html(report):
    title = f"Evaluation comparison — {report['split']} / {report['phase']}"
    header = '<tr><th>Metric</th>' + ''.join('<th>' + escape(c) + '</th>' for c in report['columns']) + '</tr>'
    rows = ''.join('<tr><th>' + escape(row['metric']) + '</th>' +
                   ''.join('<td>' + escape(str(row['values'][c])) + '</td>' for c in report['columns']) + '</tr>'
                   for row in report['rows'])
    return ('<div style="overflow-x:auto"><table><caption>' + escape(title) +
            '</caption><thead>' + header + '</thead><tbody>' + rows + '</tbody></table></div>')


def comparison_csv(report):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['Metric', *report['columns']])
    for row in report['rows']:
        writer.writerow([row['metric'], *(row['values'][c] for c in report['columns'])])
    return buffer.getvalue()
