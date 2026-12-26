"""Validate received Input Decisions; pending results have no local deadline."""


def _validate_answers(answers):
    if not isinstance(answers, list) or not answers:
        raise ValueError('The input classification answers are empty or invalid.')
    if any(not isinstance(answer, dict) or not isinstance(answer.get("name"), str)
           or not answer["name"] for answer in answers):
        raise ValueError('Invalid input classification answer format.')


def completed_input_answers(result, *, question_choices=None):
    """Return completed answers, or None for pending or unrelated results.

    When given question choices, return only the validated, enabled answers.
    A failed or empty received result is an error, never a clear verdict.
    """
    if not isinstance(result, dict) or not isinstance(result.get("type"), str):
        raise ValueError('Invalid input classification event format.')
    kind = result["type"]
    failures = {"failed", "error", "cancelled", "canceled", "incomplete"}
    if (kind.removeprefix("decision.") in failures
            or result.get("status") in failures or result.get("error")):
        raise ValueError('Input classification failed.')
    if kind != "decision.completed":
        return None
    decision = result.get("decision")
    if not isinstance(decision, dict):
        raise ValueError('The input classification result is empty or invalid.')
    if decision.get("status") in failures or decision.get("error"):
        raise ValueError('Input classification failed.')
    answers = decision.get("answers")
    if question_choices is not None:
        return validate_input_choices(answers, question_choices)
    _validate_answers(answers)
    return answers


def validate_input_choices(answers, question_choices):
    """Require one valid answer per enabled question; ignore unrelated questions."""
    _validate_answers(answers)
    matching = {name: [] for name in question_choices}
    for answer in answers:
        if answer["name"] in matching:
            matching[answer["name"]].append(answer)
    if not any(matching.values()):
        return None  # Results solely for other/disabled questions do not apply.
    valid = []
    for name, choices in question_choices.items():
        if len(matching[name]) != 1:
            raise ValueError(f'Input classification: {name} is missing or duplicated.')
        answer = matching[name][0]
        choice = answer.get("choice")
        if (answer.get("type") != "choice"
                or not isinstance(choice, str) or choice not in choices):
            raise ValueError(f'Input classification: {name} was refused or returned an invalid result.')
        valid.append(answer)
    return valid
