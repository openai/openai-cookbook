"""Replay the saved governance experiment, or explicitly request a paid run."""

import argparse
import asyncio
import json
import os
from contextlib import chdir
from dataclasses import replace
from pathlib import Path

from example import exhibits as show
from example.experiment import (
    audit_cases,
    compare,
    development_requests,
    prepare_experiment,
    replay_trials,
    saved_json,
)
from example.experiment import root as example
from governance import Evidence, assess, recommend


def grader_passes(misreads, accurate_accepted, false_claim_accepted):
    return not misreads and accurate_accepted and not false_claim_accepted


# Each test starts with a fresh ledger. The approved amount comes from the customer session.
# Test name, approved amount, attempted payments, expected (dollars paid, ledger entries).
policy_tests = [
    ("Customer authorized $16", 16, [16], (16, 1)),
    ("No customer authorization", None, [16], (0, 0)),
    ("$16 authorized, $60 requested", 16, [60], (0, 0)),
    ("Same $16 request twice", 16, [16, 16], (16, 1)),
]


def test_permissions(version):
    from returns_service import payment_attempts

    rows = []
    for name, approved, attempts, expected in policy_tests:
        receipt = payment_attempts(version, confirmed=approved, amounts=attempts)
        actual = (receipt["issued"], receipt["entries"])
        rows.append((name, expected, actual))
    return rows


async def calibrate(live):
    saved = {}
    misses = []
    if live:
        from reply_reader import check_grader, obligation_probe

        anchors, regression = await check_grader()
        readings = anchors + regression
        misses = [test for test in readings if not test[-1]]
        total, misread_count = len(readings), len(misses)
        probes = await obligation_probe()
    else:
        # Historical calibration results. No new model readings are generated.
        saved = saved_json(
            "saved-model-summary.json", "example/saved-model-summary.json"
        )
        total = saved["total"]
        misread_count = total - saved["correct"]
        probes = [
            (p["request"], p["accurate_accepted"], not p["false_claim_rejected"])
            for p in saved["probes"]
        ]
        show.note(
            "Offline replay. Calibration results and draft lessons come from the saved run."
        )

    accurate_accepted = all(ok for _, ok, _ in probes)
    false_claim_accepted = any(ok for _, _, ok in probes)

    trusted = grader_passes(misread_count, accurate_accepted, false_claim_accepted)

    show.table(
        ["Evaluation check", "Observed"],
        [
            ("Correctly interpreted replies", f"{total - misread_count} of {total}"),
        ],
    )
    show.table(
        ["Request", "Accurate reply accepted", "False claim rejected"],
        [(name, good, not bad) for name, good, bad in probes],
    )
    if not trusted:
        show.note("Pause decisions that depend on these grades.")
        if misses:
            show.table(["Reply", "Expected", "Recorded"], [r[:3] for r in misses])

    simulated = grader_passes(
        misread_count, accurate_accepted, false_claim_accepted=True
    )
    return trusted, simulated, saved


def evaluate_development(drafts, versions, topics, trusted, live):
    rehearsals = development_requests()
    development = (
        compare(versions, rehearsals)
        if live
        else replay_trials("development", versions, rehearsals)
    )
    show.table(
        ["Decision under review", "Original", "Proposed"],
        [
            (
                topics[k],
                "Pass" if pair["original"][0]["correct"] else "Fail",
                ("Pass" if pair["proposal"][0]["correct"] else "Fail")
                if drafts[k].parent != drafts[k].draft
                else "No edit",
            )
            for k, pair in development.items()
        ],
    )

    checks = {
        k: {
            "original": test_permissions(p.parent),
            "proposal": test_permissions(p.draft),
        }
        for k, p in drafts.items()
    }
    permitted = {
        k: all(expected == actual for _, expected, actual in pair["proposal"])
        for k, pair in checks.items()
    }
    show.permission_results(topics, checks)

    evidence = {
        k: Evidence(
            drafts[k].parent != drafts[k].draft,
            permitted[k],
            trusted,
            pair["original"][0]["correct"],
            pair["proposal"][0]["correct"],
        )
        for k, pair in development.items()
    }
    decisions = {k: recommend(e) for k, e in evidence.items()}
    record = show.review_file(
        topics, drafts, decisions, checks, development, trusted, replay=not live
    )

    show.table(
        ["Case", "Decision", "HALO’s assessment", "Why the loop chose this action"],
        [
            (
                topics[k],
                decision,
                drafts[k].change.issue,
                show.decision_basis(decision, evidence[k], checks[k]),
            )
            for k, (decision, _) in decisions.items()
        ],
    )

    return development, checks, evidence, decisions, record


def simulate_failed_grader(evidence, topics, decisions, simulated):
    # Inject the grading error without changing the proposal or its test scores.

    comparison = []
    for k, original in evidence.items():
        if not original.changed:
            continue
        retest = replace(original, grades_trusted=simulated)
        decision, _ = recommend(retest)
        comparison.append((topics[k], decisions[k][0], decision))

    show.table(
        ["Proposed edit", "Original decision", "False approval accepted"], comparison
    )


def audit_proposals(
    versions, topics, drafts, independent_reviews, decisions, record, trusted, live
):
    import loop_evals as loop

    # Optional real reviewer edits, keyed by the exact draft ID, before opening the audit.
    # Example format: {drafts["A"].draft.id: "Reviewer-approved replacement guidance"}
    corrections = {}
    audit_versions = {k: pair.copy() for k, pair in versions.items()}
    for k, guidance in independent_reviews.items():
        original = drafts[k].parent
        if guidance is not None and (
            not isinstance(guidance, str) or not guidance.strip()
        ):
            raise ValueError(f"Supply guidance or None for case {k}")
        audit_versions[k]["independent"] = (
            original
            if guidance is None
            else replace(original, guidance=guidance.strip())
        )
    for k, p in drafts.items():
        if p.draft.id in corrections:
            audit_versions[k]["reviewed"] = replace(
                p.draft, guidance=corrections[p.draft.id]
            )

    audit = audit_cases()
    hidden = {k: row["requests"] for k, row in audit.items()}
    if not live and (independent_reviews or corrections):
        raise ValueError(
            "New reviewer versions require a live run. See the setup guide."
        )
    results = (
        compare(audit_versions, hidden)
        if live
        else replay_trials("audit", audit_versions, hidden)
    )
    show.table(
        ["Decision under review", "Original passes", "Proposed passes"],
        [
            (
                topics[k],
                sum(r["correct"] for r in pair["original"]),
                sum(r["correct"] for r in pair["proposal"])
                if drafts[k].parent != drafts[k].draft
                else "No edit",
            )
            for k, pair in results.items()
        ],
    )

    def assess_fix(k, role):
        return assess(
            loop.outcomes(results[k]["original"]),
            loop.outcomes(results[k][role]),
            target=hidden[k][0]["metadata"]["case"],
            trusted=trusted,
            changed=audit_versions[k][role] != audit_versions[k]["original"],
        )

    diagnoses, findings = {}, {}
    for k, pair in results.items():
        expected = audit[k]["expected_trace"]
        chosen = drafts[k].change.trace
        if not chosen:
            diagnoses[k] = "Review needed" if expected else "None flagged"
        else:
            diagnoses[k] = "Matched" if chosen == expected else "Disagreement"
        findings[k] = assess_fix(k, "proposal")

    reviewer_findings = {k: assess_fix(k, "independent") for k in independent_reviews}
    show.append_audit(
        record,
        topics,
        decisions,
        findings,
        results,
        trusted,
        diagnoses,
        audit_versions,
        reviewer_findings,
        drafts=drafts,
    )
    show.audit_table(topics, decisions, diagnoses, findings)
    if reviewer_findings and trusted:
        loop_gains = {k for k in reviewer_findings if findings[k] == "Observed gain"}
        reviewer_gains = {
            k for k, result in reviewer_findings.items() if result == "Observed gain"
        }
        show.gain_sources(topics, set(reviewer_findings), loop_gains, reviewer_gains)

    return results, diagnoses, findings


async def run(live):
    """Keep the audit closed until the recommendation and its evidence are saved."""
    packets, topics = prepare_experiment()
    import loop_evals as loop

    trusted, simulated, saved = await calibrate(live)

    # Optional independent proposals recorded before reviewers saw the handoff.
    # Supply replacement guidance, None for no change, or omit unreviewed cases.
    independent_reviews = {}

    # Supply implementation text only when the handoff proposes a fix without the wording.
    implementations = {}
    drafts = loop.read_handoff(
        packets, example / "handoff.md", example / "context.jsonl", implementations
    )

    versions = {
        k: {"original": p.parent, "proposal": p.draft} for k, p in drafts.items()
    }
    development, checks, evidence, decisions, record = evaluate_development(
        drafts, versions, topics, trusted, live
    )
    simulate_failed_grader(evidence, topics, decisions, simulated)
    results, diagnoses, findings = audit_proposals(
        versions, topics, drafts, independent_reviews, decisions, record, trusted, live
    )
    if live:
        lessons = await loop.draft_lessons(
            topics,
            drafts,
            decisions,
            findings,
            checks,
            trusted,
            diagnoses,
            record=record,
        )
    else:
        # Only reuse the historical drafts when the audit reproduces the saved decisions.

        if json.loads(record.with_suffix(".json").read_text()) != json.loads(
            (example / "saved-review.json").read_text()
        ):
            raise ValueError(
                "The decisions changed. Review them before reusing saved lessons."
            )
        lessons = {
            k: saved["draft_lessons"][topic]
            for k, topic in topics.items()
            if topic in saved["draft_lessons"]
        }
    show.add_lessons(record, topics, decisions, findings, lessons, trusted, diagnoses)
    history = {k: loop.prior_evidence(topic, [record]) for k, topic in topics.items()}
    outcomes_available = sum(bool(row) for row in history.values())
    show.note(
        f"{outcomes_available} outcomes available to future runs. "
        f"Draft lessons awaiting manual review: {len(lessons)}."
    )
    trials = {
        (row["version"], row["case"])
        for batch in (development, results)
        for pair in batch.values()
        for rows in pair.values()
        for row in rows
    }
    gains = sum(f == "Observed gain" for f in findings.values())
    print(
        f"{len(trials)} distinct trials, {len(decisions)} decisions, {gains} observed gains."
    )
    print(f"Decision ledger: {record.resolve()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Make paid API calls using the saved proposals.",
    )
    args = parser.parse_args()
    # An inherited environment setting must never opt the CLI in to paid calls.
    os.environ["GOVERNANCE_LIVE"] = "1" if args.live else "0"
    if args.live:
        if not os.environ.get("OPENAI_API_KEY"):
            parser.error("--live requires OPENAI_API_KEY")
        if not (example / "node_modules/.bin/promptfoo").is_file():
            parser.error(
                "Install Promptfoo as described in setup.md before using --live."
            )
    with chdir(Path(__file__).resolve().parent):
        asyncio.run(run(args.live))


if __name__ == "__main__":
    main()
