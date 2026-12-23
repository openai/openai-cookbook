# Check scanner evidence

Use the [walkthrough](../security_scanners_with_agents_sdk.md) to compare Bandit and Ruff findings on three Python files from [OWASP crAPI](https://github.com/OWASP/crAPI/tree/700f03d12a392d9e408260b4beae72ed02a4a1a4). The [Agents SDK review](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals) is optional. Treat all source as untrusted input.

## Start offline

Use macOS or Linux with [uv](https://docs.astral.sh/uv/) and Python 3.14. From the repository root, run these commands. The first run installs dependencies. Keep this folder together, including [review.py](review.py), [evidence.py](evidence.py) and [requirements.txt](requirements.txt).

```bash
cd examples/agents_sdk/security_scanners
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python review.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_review.py -v
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff format --check .
```

The first command after `cd` runs both scanners on the same short text fixture. Expect four alerts, two observations on one call, no model, and no suggested task. The [tests](test_review.py) include scanner failures, digest drift, invalid references, reviewer disagreement, credential isolation and the real local scanner commands.

## Scan the pinned files

Stay in the example directory. This command downloads the three approved public files from GitHub. It checks the source hashes and each scanner's expected results before grouping by enclosing call. It never imports or runs those files.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python review.py --scan
```

Expect 12 alerts, six observations and four calls. A report with fewer alerts would indicate a change to investigate. Keep the exact-match requirement specific to this controlled exercise.

## Run the paid review

Set `OPENAI_API_KEY` in the shell for a project with access to `gpt-6-luna`. The next command downloads and scans the same files and sends the expressions, identifiers, schema and instructions to OpenAI. The two specialist runs and one cross-check are billable. No agent has tools. SDK tracing is disabled and model requests set `store=False`. Scanner scratch directories are temporary. The report goes to standard output. Remove any redirected reports after review.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python review.py --live
```

Inspect all six observations. `corroborated` indicates agreement on a source pattern. It doesn't prove exploitability. `manual_review` means you should investigate the difference. If the program exits without a report, check model access, downloads and the pinned file hashes and tool versions. Never skip a failed coverage check. The program doesn't send a Codex task or edit a repository.

## Maintain the example

Confirm a maintainer and review date for this candidate. On model or dependency changes, repeat the offline tests, scan and live review. For any proposed change to the training files, review each source file and rule before updating the revision, hashes or line expectations. The current Python exercise intentionally limits the input to this one snapshot.
