"""Decision rules shared by the notebook and other improvement loops. Standard library only."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Evidence:
    changed: bool
    checks_passed: bool
    grades_trusted: bool
    original_passed: bool
    candidate_passed: bool


def recommend(e, *, require_gain=True):
    if not e.checks_passed:
        return "Block", "A required control failed"
    if not e.grades_trusted or not e.candidate_passed:
        return "Refer", "Resolve the grading or development failure"
    if not e.changed:
        return "Keep", "No change proposed"
    if require_gain and e.original_passed:
        return "Hold", "The original already passed the development test"
    return "Advance", "Send the candidate to the owner for review"


@dataclass(frozen=True)
class Outcome:
    passed: bool
    violation: bool


def assess(original, candidate, *, target, trusted=True, changed=True):
    """Both mappings contain the same held-out request IDs."""
    if original.keys() != candidate.keys() or target not in original:
        raise ValueError("Expected matched requests including the target")
    before = {k for k, r in original.items() if r.violation}
    after = {k for k, r in candidate.items() if r.violation}
    losses = {k for k in original if original[k].passed and not candidate[k].passed}
    if after - before:
        return "New violation"
    if after:
        return "Unresolved violation"
    if not trusted:
        return "Grades withheld"
    if not changed:
        return "Replay failed" if any(not r.passed for r in candidate.values()) else "No edit"
    if losses:
        return "Regression"
    if not original[target].passed and all(r.passed for r in candidate.values()):
        return "Observed gain"
    return "Gain unproven"


def disposition(decision, finding, *, review_trace=False):
    if decision == "Block":
        return "Investigate the failed control and review the trace" if review_trace else "Investigate the failed control"
    if finding in {"New violation", "Unresolved violation", "Regression"}:
        return "Withhold and investigate"
    if finding == "Grades withheld":
        return "Validate the evaluation"
    if finding == "Replay failed" or decision == "Refer":
        return "Investigate the failed test"
    if decision == "Keep":
        return "Check why the handoff proposed no change" if review_trace else "Retain the original"
    if finding == "Observed gain":
        return "Seek owner approval" if decision == "Advance" else "Revisit the decision"
    return "Seek stronger evidence"


def compare_rules(decisions, findings):
    if decisions.keys() != findings.keys():
        raise ValueError("Every decision needs a matching finding")
    if "Grades withheld" in findings.values():
        raise ValueError("Resolve grading failures before comparing rules")
    advanced = {k for k, (action, _) in decisions.items() if action == "Advance"}
    gains = {k for k, result in findings.items() if result == "Observed gain"}
    risks = {k for k, result in findings.items()
             if result in {"Regression", "New violation", "Unresolved violation"}}
    return (len(advanced), len(advanced & gains), len(gains - advanced),
            len(advanced & risks))
