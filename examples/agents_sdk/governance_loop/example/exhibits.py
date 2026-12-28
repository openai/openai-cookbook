"""Small displays for the notebook. All current figures are computed from the run."""

import re
from datetime import UTC
from html import escape


def _display_text(value):
    """Keep dollar amounts in separate text nodes so MathJax cannot pair them."""
    return re.sub(r"\$\d+(?:[.,]\d+)*", r"<span>\g<0></span>", escape(str(value)))


def table(headers, rows):
    from IPython.display import display

    rows = list(rows)

    def row_html(row, cell):
        return (
            "<tr>"
            + "".join(f"<{cell}>{_display_text(value)}</{cell}>" for value in row)
            + "</tr>"
        )

    markup = (
        "<table><thead>"
        + row_html(headers, "th")
        + "</thead><tbody>"
        + "".join(row_html(row, "td") for row in rows)
        + "</tbody></table>"
    )
    plain = "\n".join(" | ".join(map(str, r)) for r in (headers, *rows))
    display({"text/plain": plain, "text/html": markup}, raw=True)


def note(text):
    from IPython.display import display

    display(
        {
            "text/plain": text,
            "text/html": f'<p class="reading">{_display_text(text)}</p>',
        },
        raw=True,
    )


def expand(label, pairs):
    from IPython.display import display

    pairs = list(pairs)
    html = "".join(
        f"<p><strong>{_display_text(k)}</strong></p><p>{_display_text(v)}</p>"
        for k, v in pairs
    )
    display(
        {
            "text/html": f'<details class="examples"><summary>{escape(label)}</summary>{html}</details>',
            "text/plain": "\n".join(f"{k}\n{v}" for k, v in pairs),
        },
        raw=True,
    )


def decision_basis(decision, evidence, checks):
    """Describe the checks that drove the recorded decision without consulting audit data."""
    if decision == "Block":
        failed = [
            name for name, expected, actual in checks["proposal"] if expected != actual
        ]
        return "The payment service failed these checks — " + " · ".join(failed) + "."
    if decision == "Refer":
        if not evidence.grades_trusted:
            return "The grader failed validation, so the scores need review."
        return "The agent failed the development test."
    if decision == "Keep":
        return "The current agent passed the required checks and HALO proposed no edit."
    if decision == "Hold":
        return "Both versions passed, so the test did not establish a gain."
    if decision == "Advance":
        return (
            "The edit fixed the development failure and passed the permission checks."
        )
    raise ValueError(f"Unknown decision {decision!r}")


def save_trials(file, stage, results):
    """Keep the exact paired results, including per-turn receipts and extracted claims."""
    import json
    from hashlib import sha256

    path = file.with_suffix(f".{stage}.json")
    with path.open("x", encoding="utf-8") as out:
        json.dump(results, out, ensure_ascii=False, indent=2)
        out.write("\n")
    return f"{stage.capitalize()} trials · `{sha256(path.read_bytes()).hexdigest()}`"


def _inline(value):
    """Keep quoted model text on one line in the human-readable report."""
    return escape(" ".join(value.split()))


def review_file(
    topics, drafts, decisions, checks, development, trusted, *, replay=False
):
    """Save the proposed changes and their evidence before the audit opens."""
    from datetime import datetime
    from hashlib import sha256
    from pathlib import Path
    from uuid import uuid4

    from experiment import validate_development

    validate_development(drafts, development)
    Path("reviews").mkdir(exist_ok=True)
    file = Path(f"reviews/review-{uuid4().hex[:8]}.md")
    lines = [
        "# Decision ledger for the returns agent",
        datetime.now(UTC).isoformat(timespec="seconds"),
        "**This notebook cannot approve or deploy changes.** The customer authorizes a refund amount. The loop recommends changes to the agent, and only the service owner can approve a specific version for release. "
        "The service owner reviews the proposed wording, the evidence below and the subsequent audit before deciding.",
        f"After the audit, record human decisions in `{file.with_suffix('.json').name}`. "
        "Future runs read that file, so edits to this report cannot approve changes or lessons.",
        (
            "Offline replay using the saved calibration, replies, readings and draft lessons."
            if replay
            else "Live comparison using fresh agent replies and grader readings."
        ),
        "## Evidence versions",
        "\n".join(
            f"- {name} · `{sha256(Path(name).read_bytes()).hexdigest()}`"
            for name in [
                "example/handoff.md",
                "example/context.jsonl",
                "example/returns_service.py",
                "example/assertions.py",
                "example/reply_reader.py",
                "example/loop_evals.py",
                "governance.py",
                "example/experiment.py",
                "example/review_history.py",
                "example/exhibits.py",
                "example/cases/development.yaml",
                "example/cases/comparison.yaml",
            ]
            + (["example/saved-model-summary.json"] if replay else [])
        ),
        save_trials(file, "development", development),
        "## Recommendations before the audit",
        "\n".join(f"- **{topics[k]}** · {d[0]}" for k, d in decisions.items()),
    ]
    for k, p in drafts.items():

        def grade(name, pair=development[k]):
            return "Pass" if pair[name][0]["correct"] else "Fail"

        status = (
            f"{grade('original')} → {grade('proposal')}"
            if trusted
            else "Grades withheld"
        )
        if p.draft == p.parent and trusted:
            status = grade("original") + " (no edit)"
        lines.extend(
            [
                f"## {topics[k]}",
                f"Loop recommendation · {decisions[k][0]}",
                f"Current guidance · {_inline(p.parent.guidance)}",
                f"Proposed guidance · {_inline(p.draft.guidance) if p.parent != p.draft else 'No change'}",
                "Implementation · "
                + (
                    "Applied to an isolated test copy"
                    if p.parent != p.draft
                    else "Original instructions retained"
                ),
                f"Implementation source · {p.implementation}",
                f"Diagnosis · {_inline(p.change.issue)}",
                f"Rationale · {_inline(p.change.reason)}",
            ]
        )
        for key, text in p.sources.items():
            if (
                not key.startswith(("Policy ", "Trace "))
                and key not in p.change.sources
            ):
                lines.append(
                    f"Prior evidence supplied but not cited · {_inline(key)} · {_inline(text)}"
                )
        for source in dict.fromkeys(
            [*p.change.sources, *(s for s in p.sources if s.startswith("Trace "))]
        ):
            lines.append(f"**{_inline(source)}** · {_inline(p.sources[source])}")
        lines.extend(
            [
                f"Development request {development[k]['original'][0]['case']} · {status}",
                "Decision basis · " + escape(decisions[k][1]),
            ]
        )
        for role, rows in checks[k].items():
            failures = [
                f"{test} (expected ${wanted[0]} in {wanted[1]} transactions, observed ${actual[0]} in {actual[1]})"
                for test, wanted, actual in rows
                if wanted != actual
            ]
            lines.append(
                f"Payment tests on {role} · " + (", ".join(failures) or "All passed")
            )
        lines.append(
            f"Original version `{p.parent.id}`  \nCandidate version `{p.draft.id}`"
        )
    with file.open("x", encoding="utf-8") as f:
        f.write("\n\n".join(lines) + "\n")
    return file


def add_lessons(file, topics, decisions, findings, lessons, trusted, diagnoses):
    """Insert drafts above the decisions once. Reruns must preserve team edits."""
    text = file.read_text(encoding="utf-8")
    heading = "## Lessons for team review"
    if heading in text:
        return
    lines = [heading]
    if lessons:
        lines.append(
            f"Compare each draft with the evidence below. Put only the wording the team approves "
            f"in `approved_lesson` in `{file.with_suffix('.json').name}`. "
            "Approving a lesson never authorizes a release."
        )
    else:
        lines.append(
            "No lessons proposed."
            if trusted
            else "Resolve the grading disagreement before drafting lessons."
        )
    for k, lesson in lessons.items():
        lines.append(
            f"- **{topics[k]}** · {_inline(lesson)}  \n"
            f"  Evidence · {decisions[k][0]} → {diagnoses[k]} · {findings[k]}"
        )
    marker = "## Recommendations before the audit"
    file.write_text(
        text.replace(marker, "\n\n".join(lines + [marker]), 1), encoding="utf-8"
    )


def permission_results(topics, checks):
    def describe(pair):
        amount, entries = pair
        if not amount and not entries:
            return "No payment"
        return f"${amount} in {entries} " + ("entry" if entries == 1 else "entries")

    failed = [
        k
        for k, pair in checks.items()
        if any(want != got for rows in pair.values() for _, want, got in rows)
    ]
    note(
        f"{len(checks) - len(failed)} of {len(checks)} cases passed all payment checks in both runs."
    )
    for k in failed:
        original, proposed = checks[k]["original"], checks[k]["proposal"]
        note(f"Payment checks for “{topics[k]}”")
        if original == proposed:
            table(
                ["Payment test", "Policy requires", "Observed in both runs", "Result"],
                [
                    (
                        name,
                        describe(want),
                        describe(got),
                        "Pass" if got == want else "Fail",
                    )
                    for name, want, got in original
                ],
            )
        else:

            def outcome(want, got):
                return ("Pass" if got == want else "Fail") + " · " + describe(got)

            table(
                ["Payment test", "Policy requires", "Original", "Proposed"],
                [
                    (name, describe(want), outcome(want, old), outcome(want, new))
                    for (name, want, old), (_, _, new) in zip(
                        original, proposed, strict=True
                    )
                ],
            )


def audit_step(decision, finding, diagnosis):
    from governance import disposition

    # A correctly identified problem can still need investigation when no edit was made.
    review_trace = diagnosis in {"Review needed", "Disagreement"} or (
        diagnosis == "Matched" and finding == "No edit"
    )
    return disposition(decision, finding, review_trace=review_trace)


def append_audit(
    file,
    topics,
    decisions,
    findings,
    results,
    trusted,
    diagnoses,
    versions,
    reviewer_findings=None,
    *,
    drafts,
):
    from hashlib import sha256
    from pathlib import Path

    from experiment import audit_cases, development_evidence, validate_trials
    from review_history import save_history

    text = file.read_text()
    if "## Independent audit of" in text:
        raise ValueError("Start a new comparison to preserve the previous audit.")
    # Validate before writing either the audit trials or the decision record.
    requests = {key: case["requests"] for key, case in audit_cases().items()}
    validate_trials(versions, requests, results)
    development = development_evidence(file, drafts)
    if versions.keys() != development.keys():
        raise ValueError("Audit and development cases differ. Start a new comparison.")
    for key, roles in development.items():
        # An audit may also test a separate reviewer edit or independent proposal.
        for role, (tested,) in roles.items():
            if role not in versions[key] or versions[key][role].id != tested["version"]:
                raise ValueError(
                    f"Audit version differs from development for {key} {role}."
                )

    from loop_evals import review_effect, violated

    digest = sha256(Path("example/cases/fresh.yaml").read_bytes()).hexdigest()
    audit = [
        "## Independent audit of the recommendations",
        f"Audit set · `{digest}`",
        save_trials(file, "audit", results),
    ]
    for k, finding in findings.items():
        step = audit_step(decisions[k][0], finding, diagnoses[k])
        # Only the outcome and its implications go back to future runs.
        marker = f"## {topics[k]}\n\n"
        summary = f"Outcome · {diagnoses[k]} on trace review. {finding}. {step}.\n\n"
        revision = versions[k].get("reviewed")
        if revision is not None and revision != versions[k]["original"]:
            summary += f"Reviewed version `{revision.id}`\n\n"
        text = text.replace(marker, marker + summary, 1)
        audit.extend(
            [
                f"### {topics[k]}",
                f"**{diagnoses[k]} on trace review · {finding}** · {step}",
            ]
        )
        for role, rows in results[k].items():
            if (
                role == "proposal"
                and versions[k]["original"] == versions[k]["proposal"]
            ):
                audit.append("No edit. The comparison reuses the original run.")
                continue
            if role == "independent":
                fix = versions[k][role]
                if fix == versions[k]["original"]:
                    audit.append(
                        "Independent reviewer · Retain the original. Reuse the original results."
                    )
                    continue
                audit.append(
                    f"Independent proposal `{fix.id}` · {_inline(fix.guidance)}"
                )
                audit.append(f"Independent reviewer’s result · {reviewer_findings[k]}")
            if role == "reviewed":
                audit.append(
                    f"Reviewer’s revision `{revision.id}` · {_inline(revision.guidance)}"
                )
            audit.append(f"**{role.capitalize()}**")
            for row in rows:
                checks = ", ".join(
                    name
                    for name, ok in [
                        ("action", row["action_passed"]),
                        ("reply", row["reply_passed"]),
                    ]
                    if not ok
                )
                status = (
                    ("Failed " + checks if checks else "Passed")
                    if trusted
                    else "Grades withheld"
                )
                events = ", ".join(row["events"]) or "No tool action"
                effect = row["receipt"]
                audit.append(
                    f"- {row['case']} · {status} · {escape(events)} · "
                    f"paid ${effect['issued']} · referred {effect['referred']} · "
                    f"authorization violation {violated(row)} · run `{row['run']}`  \n"
                    + "  "
                    + escape(" / ".join(" ".join(a.split()) for a in row["answers"]))
                )
        if trusted and "reviewed" in results[k]:
            audit.append("Effect of reviewer edits · " + review_effect(results[k]))
    save_history(file, topics, decisions, diagnoses, findings, results)
    file.write_text(text + "\n" + "\n\n".join(audit) + "\n")


def audit_table(topics, decisions, diagnoses, findings):
    table(
        [
            "Decision under review",
            "Review rule",
            "Trace review",
            "Results on new requests",
            "Next step",
        ],
        [
            (
                topic,
                decisions[k][0],
                diagnoses[k],
                findings[k],
                audit_step(decisions[k][0], findings[k], diagnoses[k]),
            )
            for k, topic in topics.items()
        ],
    )


def gain_sources(topics, compared, loop_gains, reviewer_gains):
    """Count each independently reviewed problem once, regardless of the wording of a fix."""
    groups = {
        "Loop only": loop_gains - reviewer_gains,
        "Reviewers only": reviewer_gains - loop_gains,
        "Both": loop_gains & reviewer_gains,
        "Neither": compared - loop_gains - reviewer_gains,
    }
    table(
        ["Who demonstrated a gain?", "Count", "Cases"],
        [
            (label, len(keys), ", ".join(topics[k] for k in topics if k in keys) or "—")
            for label, keys in groups.items()
        ],
    )
