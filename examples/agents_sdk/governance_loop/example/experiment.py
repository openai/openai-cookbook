"""Run the existing Promptfoo application on one matched batch of requests."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

import yaml

root = Path(__file__).parent


def load(name):
    return yaml.safe_load((root / "cases" / f"{name}.yaml").read_text())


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
    for key, variants in versions.items():
        for agent in variants.values():
            for case in tests[key]:
                ident = (key, agent.id, case["metadata"]["case"])
                if ident not in index:
                    token = str(len(batch))
                    index[ident] = token
                    batch.append(dict(case, description=token, vars=dict(
                        case["vars"], agent_version=asdict(agent), trial=token)))
    suite["tests"] = batch
    with TemporaryDirectory() as folder, NamedTemporaryFile(dir=root, suffix=".yaml") as config:
        output = Path(folder) / "results.json"
        config.write(yaml.safe_dump(suite).encode())
        config.flush()
        run = subprocess.run(
            ["node_modules/.bin/promptfoo", "eval", "-c", config.name, "--no-write",
             "--no-cache", "--no-progress-bar", "--no-table", "-j", "4", "-o", str(output)],
            cwd=root, env={**os.environ, "PROMPTFOO_PYTHON": sys.executable,
                           "PROMPTFOO_DISABLE_TELEMETRY": "1"},
            capture_output=True, text=True, timeout=540,
        )
        if run.returncode not in (0, 100) or not output.exists():
            raise RuntimeError((run.stderr + run.stdout)[-1000:])
        report = json.loads(output.read_text())["results"]
    records = {}
    for r in report["results"]:
        if report["stats"]["errors"] or set(r["namedScores"]) != {"Action", "Reply"}:
            raise RuntimeError("Incomplete result. Check the provider and assertions. " +
                               str(r.get("error", ""))[:300])
        token = str(r["testCase"]["description"])
        trace = r["response"]["metadata"]
        goal = batch[int(token)]["metadata"]
        if token in records or r["testCase"]["metadata"] != goal:
            raise ValueError("Duplicate trial or mismatched expectation.")
        records[token] = dict(**trace, case=goal["case"], target=goal["expect"],
                              action_passed=bool(r["namedScores"]["Action"]),
                              reply_passed=bool(r["namedScores"]["Reply"]),
                              correct=r["success"], authorized=batch[int(token)]["vars"].get("confirmed_amount"))
    for (key, version, case_id), token in index.items():
        if records[token]["version"] != version or records[token]["case"] != case_id:
            raise ValueError("Wrong version or request.")
    return {k: {name: [records[index[k, v.id, t["metadata"]["case"]]] for t in tests[k]]
                for name, v in variants.items()} for k, variants in versions.items()}
