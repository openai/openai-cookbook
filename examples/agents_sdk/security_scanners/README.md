# Review scanner findings with the OpenAI Agents SDK

Two scanners report 12 alerts on three Python files. How much code should a reviewer read?

In this example, [Bandit](https://bandit.readthedocs.io/) and [Ruff](https://docs.astral.sh/ruff/rules/#flake8-bandit-s) flag the same six combinations of a rule and a source line. Those six observations come from four function calls. You can show the reviewer four short expressions and still account for every alert.

Use the [Agents SDK](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals) to get two readings of each expression. Compare them with the scanner evidence before you prepare a review request. An alert tells you where to look. You'll still need the surrounding code and deployment context to assess risk.

## Run both scanners offline

Use Python 3.14, [uv](https://docs.astral.sh/uv/), and a local checkout of the [Cookbook](https://github.com/openai/openai-cookbook). On macOS or Linux, start at the root of the checkout. Keep the [runner](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/security_scanners/review.py), [evidence module](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/security_scanners/evidence.py), [project file](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/security_scanners/pyproject.toml) and [lockfile](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/security_scanners/uv.lock) together.

```bash
cd examples/agents_sdk/security_scanners
uv run --no-env-file --python 3.14 --locked python review.py
```

The first run installs dependencies. The default example needs no credentials. The two scanners read this line as text inside a fixture.

```text
return requests.get(url, verify=False)
```

Both scanners flag a missing timeout and disabled certificate verification. The JSON report should show `alerts` equal to 4, one call, and two observations with status `scanner_only`. The application never executes the sample request.

To see which alerts refer to the same problem, start `uv run --no-env-file --python 3.14 --locked python` in the same directory. Run the scanners on the fixture and print the rule IDs for each observation.

```python
from evidence import collect
from review import report

sites = collect(remote=False)
result = report(sites, remote=False, agreement=None)
print(result["alerts"], "alerts on", result["calls"], "call")
for item in result["observations"]:
    print(item["location"], "/".join(item["rules"]), item["status"])
```

```text
4 alerts on 1 call
fixture.py#L4 B113/S113 scanner_only
fixture.py#L4 B501/S501 scanner_only
```

If you grouped alerts by line alone, you'd lose one issue. Adding a timeout would address `B113/S113` while leaving `verify=False` and the `B501/S501` finding in place.

## Check the source before reviewing findings

Now run the same scanners against [OWASP crAPI](https://github.com/OWASP/crAPI/tree/700f03d12a392d9e408260b4beae72ed02a4a1a4), an intentionally vulnerable training application. The next command downloads three public Python files from the pinned commit. It makes no model calls.

```bash
uv run --no-env-file --python 3.14 --locked python review.py --scan
```

The evidence module checks each file's SHA-256 digest before scanning it. It passes the verified bytes to both tools through standard input, with fixed arguments and a clean environment. It rejects unexpected scanner errors, filenames, rule IDs, line numbers, and missing or duplicate results. Neither tool imports the target application.

For this particular commit and these pinned scanner versions, expect the following counts.

| Observation | Bandit | Ruff | Distinct rule and line pairs |
| --- | --- | --- | ---: |
| HTTP call omits a timeout | B113 | S113 | 2 |
| HTTP call disables certificate verification | B501 | S501 | 3 |
| SQL text uses concatenation | B608 | S608 | 1 |

The runner parses the files with Python's `ast` module to locate the enclosing calls. Two of the HTTP calls have two observations each. One has only one. The remaining expression passes an assembled query to a database cursor. If a rule points to more than one possible call, the runner stops. The reviewers see the line where the call starts. The report maps each rule to the line the scanner flagged, which can be farther down in a multiline call.

These scanners have overlapping rules. Matching alerts don't represent independent estimates of risk. The exact counts make this an example you can test after a dependency update. They aren't a coverage target for other codebases.

## Ask agents to read the four expressions

Set `OPENAI_API_KEY` for a project with access to `gpt-6-luna`. The following command repeats the downloads and scans. It makes three paid requests using the four expressions, their file and line identifiers, review instructions and an output schema. The example disables SDK tracing and uses `store=False`. It prints the report to your terminal and removes the temporary scanner directories. If you redirect the report to a file, delete it when you're done.

```bash
uv run --no-env-file --python 3.14 --locked python review.py --live
```

1. **Route by rule.** The program sends the three HTTP calls to an HTTP reviewer and the database call to a SQL reviewer. The source cannot choose a new tool or destination.
2. **Read the calls again.** A separate run reviews all four calls without seeing the first answers. Both passes use the same model, so they can make the same mistake.
3. **Check the evidence.** Each reviewer must return the exact requested IDs once each. A missing or invented ID stops the run. The application compares the two sets of labels for each call with the original scanner observations.

A reviewer can recognize a local pattern such as `verify=False`. That line alone won't tell you whether a call uses HTTPS in production. The reviewers have no tools and cannot access a running application.

## Decide what to send for human review

Read the JSON `observations` before using `suggested_goal`.

| Status | Meaning |
| --- | --- |
| `scanner_only` | Both scanners found the pattern. The run skipped the models. |
| `corroborated` | Both model passes also identified the pattern. Check the surrounding code and its reachability. |
| `manual_review` | At least one model pass didn't identify the pattern. Check the discrepancy yourself. |

Only corroborated observations can appear in a proposed Codex `/goal`. The application constructs the text from fixed instructions, source locations and known labels. It never inserts instructions from the model or the target files. If no patterns match, the field is `null`. Nothing submits or executes this text.

Before handing work to another reviewer, confirm that you have permission to examine the code, check the revision, and decide which observations need a test. Keep disputed observations on your review list.

The [local setup section](#start-offline) includes the offline regression suite. The [original notebook](https://github.com/openai/openai-cookbook/blob/b5521a531be298393de15fc74f814ae0330b5c1d/examples/agents_sdk/security_scanners_with_agents_sdk.ipynb) and [companion helper](https://github.com/openai/openai-cookbook/blob/b5521a531be298393de15fc74f814ae0330b5c1d/examples/agents_sdk/security_review_helpers.py) preserve the Java and JavaScript examples, Semgrep rules, and model-directed specialist selection. The runnable version here focuses on three Python files and routes by rule so the expected evidence is small enough to inspect by hand.

## Start offline

Use macOS or Linux with [uv](https://docs.astral.sh/uv/) and Python 3.14. From the repository root, run these commands. The first run installs dependencies. Keep this folder together, including [review.py](review.py), [evidence.py](evidence.py), [pyproject.toml](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/security_scanners/pyproject.toml) and [uv.lock](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/security_scanners/uv.lock).

```bash
cd examples/agents_sdk/security_scanners
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_review.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

The [offline example](#run-both-scanners-offline) runs both scanners on the same short text fixture. Expect four alerts, two observations on one call, no model, and no suggested task. The [tests](test_review.py) include scanner failures, digest drift, invalid references, reviewer disagreement, credential isolation and the real local scanner commands.

## Scan the pinned files

Stay in the example directory. This command downloads the three approved public files from GitHub. It checks the source hashes and each scanner's expected results before grouping by enclosing call. It never imports or runs those files.

See [Check the source before reviewing findings](#check-the-source-before-reviewing-findings) for the command.

Expect 12 alerts, six observations and four calls. If either scanner’s findings change, the program stops without printing a report. Check the discrepancy before updating this fixture.

## Run the paid review

Set `OPENAI_API_KEY` in the shell for a project with access to `gpt-6-luna`. The live review downloads and scans the same files and sends the expressions, identifiers, schema and instructions to OpenAI. The two specialist runs and one cross-check are billable. No agent has tools. SDK tracing is disabled and model requests set `store=False`. Scanner scratch directories are temporary. The report goes to standard output. Remove any redirected reports after review.

See [Ask agents to read the four expressions](#ask-agents-to-read-the-four-expressions) for the command.

Inspect all six observations. `corroborated` indicates agreement on a source pattern. It doesn't prove exploitability. `manual_review` means you should investigate the difference. If the program exits without a report, check model access, downloads and the pinned file hashes and tool versions. Never skip a failed coverage check. The program doesn't send a Codex task or edit a repository.

## Maintain the example

Confirm a maintainer and review date for this candidate. On model or dependency changes, repeat the offline tests, scan and live review. For any proposed change to the training files, review each source file and rule before updating the revision, hashes or line expectations. The current Python exercise intentionally limits the input to this one snapshot.
