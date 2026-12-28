"""Check saved grades before comparing a fresh Promptfoo run."""

import argparse
import json
import os
import shutil
import subprocess  # nosec B404 - fixed local CLI, without a shell
import tempfile
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "agents_sdk/agent_improvement"
PROVIDER = "openai:responses:gpt-6-luna"
PROMPT = (
    "Classify the request. Reply with exactly one label: "
    "RETURN, TRACK, or ADDRESS. Request: {{request}}"
)


class Case(NamedTuple):
    case_id: str
    request: str
    expected: str
    saved_answer: str
    passed: bool


# A hand-checked inventory. Keep it separate from the new runner's results.
CASES = (
    Case("parcel", "Where is my package?", "TRACK", "TRACK", True),
    Case("refund", "How can I send this back?", "RETURN", "RETURN", True),
    Case("move", "Ship to my new apartment instead.", "ADDRESS", "TRACK", False),
)


def config(live: bool) -> dict:
    provider = {
        "id": PROVIDER,
        "config": {
            "store": False,
            "reasoning": {"effort": "none"},
            "max_output_tokens": 64,
        },
    }
    return {
        "providers": [provider if live else "echo"],
        "prompts": [PROMPT if live else "{{answer}}"],
        "tests": [
            {
                "metadata": {"case_id": case.case_id},
                "vars": {"request": case.request}
                if live
                else {"answer": case.saved_answer},
                "assert": [{"type": "equals", "value": case.expected}],
            }
            for case in CASES
        ],
    }


def reconcile(rows: list, live: bool) -> dict[str, bool]:
    """Check IDs, inputs and individual grades before counting passes."""
    cases = {case.case_id: case for case in CASES}
    if not cases or len(cases) != len(CASES):
        raise ValueError("Expected unique saved IDs.")
    grades = {}
    for row in rows:
        test = row["testCase"]
        case_id = test["metadata"]["case_id"]
        if case_id not in cases or case_id in grades:
            raise ValueError("Unknown or repeated result.")
        case = cases[case_id]
        variables = {"request": case.request} if live else {"answer": case.saved_answer}
        prompt = (
            PROMPT.replace("{{request}}", case.request) if live else case.saved_answer
        )
        assertion = {"type": "equals", "value": case.expected}
        if (
            row["provider"]["id"] != (PROVIDER if live else "echo")
            or row["prompt"]["raw"] != prompt
            or test["vars"] != variables
            or test["assert"] != [assertion]
        ):
            raise ValueError("The provider, input or grader changed.")
        response = row["response"]
        answer = response["output"]
        if (
            not isinstance(answer, str)
            or not answer.strip()
            or response.get("error")
            or response.get("isRefusal")
            or response.get("cached") is not False
            or (live and response["tokenUsage"]["total"] <= 0)
            or (not live and answer != case.saved_answer)
        ):
            raise ValueError("Missing or invalid output.")
        passed = answer == case.expected
        grade = row["gradingResult"]
        (component,) = grade["componentResults"]
        if (
            component["assertion"] != assertion
            or component["pass"] is not passed
            or grade["pass"] is not passed
            or row["success"] is not passed
            or type(row["failureReason"]) is not int
            or row["failureReason"] != (0 if passed else 1)
            or (not live and passed is not case.passed)
        ):
            raise ValueError("Could not reproduce the grade.")
        grades[case_id] = passed
    if grades.keys() != cases.keys():
        raise ValueError("Partial evaluation.")
    return grades


def run(live: bool) -> dict[str, bool]:
    node = shutil.which("node")
    cli = TOOLS / "node_modules/promptfoo/dist/src/entrypoint.js"
    if not node or not cli.is_file():
        raise SystemExit("Install Node.js and run npm ci as shown in the README.")
    with tempfile.TemporaryDirectory() as home:
        path = Path(home)
        env = {
            key: os.environ[key]
            for key in ("PATH", "SystemRoot", "TMP", "TEMP", "TMPDIR")
            if key in os.environ
        }
        env.update(
            CI="1",
            HOME=home,
            USERPROFILE=home,
            PROMPTFOO_CONFIG_DIR=home,
            PROMPTFOO_DISABLE_TELEMETRY="true",
            PROMPTFOO_DISABLE_UPDATE="true",
            PROMPTFOO_DISABLE_SHARING="true",
            PROMPTFOO_DISABLE_TEMPLATE_ENV_VARS="true",
            PROMPTFOO_FAILED_TEST_EXIT_CODE="100",
        )
        if live:
            if not os.getenv("OPENAI_API_KEY", "").strip():
                raise SystemExit("Set OPENAI_API_KEY to run the paid comparison.")
            env["OPENAI_API_KEY"] = os.environ["OPENAI_API_KEY"]
            # The live provider uses HTTPS. Keep the replay and provider overrides isolated.
            for key in (
                "HTTPS_PROXY",
                "https_proxy",
                "NO_PROXY",
                "no_proxy",
                "NODE_EXTRA_CA_CERTS",
            ):
                if key in os.environ:
                    env[key] = os.environ[key]
        (path / "suite.json").write_text(json.dumps(config(live)), encoding="utf-8")
        # No user-supplied flags, shell, inherited provider settings or raw logs.
        process = subprocess.run(  # nosec B603
            [
                node,
                str(cli),
                "eval",
                "-c",
                "suite.json",
                "-o",
                "report.json",
                "--no-cache",
                "--no-write",
                "--no-share",
                "--no-progress-bar",
                "--no-table",
            ],
            env=env,
            cwd=path,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )
        if process.returncode not in (0, 100):
            raise ValueError("The runner failed.")
        report = json.loads((path / "report.json").read_text(encoding="utf-8"))
        grades = reconcile(report["results"]["results"], live)
        if process.returncode != (0 if all(grades.values()) else 100):
            raise ValueError("The run status disagrees with the grades.")
        return grades


def compare(live: bool) -> None:
    saved = run(False)
    print(
        f"Replay matched all {len(saved)} saved grades ({sum(saved.values())} passed)."
    )
    if live:
        fresh = run(True)
        print(f"Live: {sum(fresh.values())}/{len(fresh)} passed.")
        for key in sorted(saved):
            if saved[key] != fresh[key]:
                print(key, "improved" if fresh[key] else "regressed")
            elif not fresh[key]:
                print(key, "still failing")
        if not all(fresh.values()):
            raise SystemExit("Review failing live cases before accepting this run.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Also run paid Responses requests."
    )
    parser.add_argument(
        "--show-config",
        action="store_true",
        help="Print the selected suite without running it.",
    )
    options = parser.parse_args()
    if options.show_config:
        print(json.dumps(config(options.live), indent=2))
        raise SystemExit
    try:
        compare(options.live)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.TimeoutExpired,
    ):
        raise SystemExit(
            "Incomplete comparison. Check the locked install, coverage and provider access."
        ) from None


if __name__ == "__main__":
    main()
