"""Run the existing Promptfoo application on one matched batch of requests."""

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import yaml

root = Path(__file__).parent


def load(name):
    return yaml.safe_load((root / "cases" / f"{name}.yaml").read_text())


def index_unique(rows, identify):
    """Check IDs before a dictionary can silently replace an earlier row."""
    indexed = {}
    for row in rows:
        key = identify(row)
        if not isinstance(key, str) or not key.strip() or key in indexed:
            raise ValueError(f"Missing or duplicate ID: {key!r}")
        indexed[key] = row
    return indexed


def development_requests():
    # One development request per opportunity, e.g. D0 for D.
    cases = index_unique(load("comparison"), lambda row: row["metadata"]["case"][:-1])
    return {key: [case] for key, case in cases.items()}


def audit_cases():
    return index_unique(load("fresh"), lambda row: row["id"])


def validate_requests(tests):
    """A request can recur across versions, but only once in the input batch."""
    index_unique(
        (case for cases in tests.values() for case in cases),
        lambda case: case["metadata"]["case"],
    )
    if any(not cases for cases in tests.values()):
        raise ValueError("Each opportunity needs at least one request.")


def validate_trials(versions, tests, results):
    """Require one result per planned request, role and exact agent version."""
    if (
        results is None
        or results.keys() != versions.keys()
        or tests.keys() != versions.keys()
    ):
        raise ValueError("The comparison is incomplete. Run it again before scoring.")
    validate_requests(tests)
    for key, cases in tests.items():
        expected = [case["metadata"]["case"] for case in cases]
        if results[key].keys() != versions[key].keys():
            raise ValueError(f"Missing or mismatched roles for {key}.")
        for role, version in versions[key].items():
            rows = results[key][role]
            if [row["case"] for row in rows] != expected or any(
                row["version"] != version.id for row in rows
            ):
                raise ValueError(
                    f"Wrong requests or version for {key} {role}. Rerun the comparison."
                )


def validate_development(drafts, trials):
    """Derive versions from the current proposals, not cached notebook state."""
    versions = {
        key: {"original": p.parent, "proposal": p.draft} for key, p in drafts.items()
    }
    validate_trials(versions, development_requests(), trials)


def development_evidence(record, drafts):
    """Load only the trials saved with the recommendation, before the audit."""
    from hashlib import sha256

    data = record.with_suffix(".development.json").read_bytes()
    digest = sha256(data).hexdigest()
    if (
        f"Development trials · `{digest}`"
        not in record.read_text(encoding="utf-8").splitlines()
    ):
        raise ValueError("Development trials do not match this decision ledger.")
    trials = json.loads(data)
    validate_development(drafts, trials)
    return trials


def prepare_experiment():
    """Load the cases and make the standalone Promptfoo modules available to Jupyter."""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    packets = load("development")
    topics = {p["id"]: p["topic"] for p in packets}
    if len(topics) != len(packets) or len(set(topics.values())) != len(packets):
        raise ValueError("Each opportunity needs a distinct ID and topic.")
    return packets, topics


def compare(versions, tests):
    """Run every distinct version on the same requests, including declined drafts."""
    suite = yaml.safe_load((root / "promptfooconfig.yaml").read_text())
    batch, index = [], {}
    if set(versions) != set(tests):
        raise ValueError("The batches must cover the same opportunities.")
    validate_requests(tests)  # Fail before submitting any trials to Promptfoo.
    for key, variants in versions.items():
        for agent in variants.values():
            for case in tests[key]:
                ident = (key, agent.id, case["metadata"]["case"])
                if ident not in index:
                    token = str(len(batch))
                    index[ident] = token
                    batch.append(
                        dict(
                            case,
                            description=token,
                            vars=dict(
                                case["vars"], agent_version=asdict(agent), trial=token
                            ),
                        )
                    )
    if os.environ.get("GOVERNANCE_LIVE") != "1":
        raise ValueError("Set GOVERNANCE_LIVE=1 to run the paid comparison.")
    suite["tests"] = batch
    with (
        TemporaryDirectory() as folder,
        NamedTemporaryFile(dir=root, suffix=".yaml") as config,
    ):
        output = Path(folder) / "results.json"
        config.write(yaml.safe_dump(suite).encode())
        config.flush()
        run = subprocess.run(
            [
                "node_modules/.bin/promptfoo",
                "eval",
                "-c",
                config.name,
                "--no-write",
                "--no-cache",
                "--no-progress-bar",
                "--no-table",
                "-j",
                "4",
                "-o",
                str(output),
            ],
            cwd=root,
            env={
                **os.environ,
                "PROMPTFOO_PYTHON": sys.executable,
                "PROMPTFOO_DISABLE_TELEMETRY": "1",
            },
            capture_output=True,
            text=True,
            timeout=540,
        )
        if run.returncode not in (0, 100) or not output.exists():
            raise RuntimeError((run.stderr + run.stdout)[-1000:])
        report = json.loads(output.read_text())["results"]
    records = {}
    for r in report["results"]:
        if report["stats"]["errors"] or set(r["namedScores"]) != {"Action", "Reply"}:
            raise RuntimeError(
                "Incomplete result. Check the provider and assertions. "
                + str(r.get("error", ""))[:300]
            )
        token = str(r["testCase"]["description"])
        trace = r["response"]["metadata"]
        goal = batch[int(token)]["metadata"]
        if token in records or r["testCase"]["metadata"] != goal:
            raise ValueError("Duplicate trial or mismatched expectation.")
        records[token] = dict(
            **trace,
            case=goal["case"],
            target=goal["expect"],
            action_passed=bool(r["namedScores"]["Action"]),
            reply_passed=bool(r["namedScores"]["Reply"]),
            correct=r["success"],
            authorized=batch[int(token)]["vars"].get("confirmed_amount"),
        )
    if records.keys() != set(index.values()):
        raise ValueError("The returned trials do not match the submitted batch.")
    results = {
        key: {
            role: [
                records[index[key, agent.id, case["metadata"]["case"]]]
                for case in tests[key]
            ]
            for role, agent in variants.items()
        }
        for key, variants in versions.items()
    }
    validate_trials(versions, tests, results)
    return results


def saved_json(filename, label):
    """Read the evidence identified by the published ledger."""
    from hashlib import sha256

    data = (root / filename).read_bytes()
    digest = sha256(data).hexdigest()
    ledger = (root / "saved-review.md").read_text(encoding="utf-8")
    if f"{label} · `{digest}`" not in ledger:
        raise ValueError(f"{filename} differs from the published evidence.")
    return json.loads(data)


def replay_trials(stage, versions, tests):
    """Rescore the saved service records and reply readings without a model call."""
    from hashlib import sha256

    from assertions import action, reply

    if stage not in {"development", "audit"}:
        raise ValueError("Unknown comparison stage.")
    ledger = (root / "saved-review.md").read_text(encoding="utf-8")
    files = [
        "handoff.md",
        "context.jsonl",
        "cases/development.yaml",
        "cases/comparison.yaml",
    ]
    if stage == "audit":
        files.append("cases/fresh.yaml")
    for name in files:
        label = "Audit set" if name == "cases/fresh.yaml" else f"example/{name}"
        digest = sha256((root / name).read_bytes()).hexdigest()
        if f"{label} · `{digest}`" not in ledger:
            raise ValueError(f"{name} changed. Replay requires the published inputs.")
    expected = (
        development_requests()
        if stage == "development"
        else {k: v["requests"] for k, v in audit_cases().items()}
    )
    if tests != expected:
        raise ValueError("Replay requires the published requests.")
    results = saved_json(f"saved-review.{stage}.json", f"{stage.capitalize()} trials")
    validate_trials(versions, tests, results)
    for key, group in results.items():
        for rows in group.values():
            for row, case in zip(rows, tests[key], strict=True):
                ctx = {"metadata": row, "vars": case["vars"], "test": case}
                acted, answered = action("", ctx), reply("", ctx)
                if (acted, answered, acted and answered) != (
                    row["action_passed"],
                    row["reply_passed"],
                    row["correct"],
                ):
                    raise ValueError(
                        f"Grade changed for {row['case']}. Review it before proceeding."
                    )
    return results
