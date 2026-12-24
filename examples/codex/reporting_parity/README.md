# Check a reporting migration with Codex

This is the runnable exercise for [Modernizing your codebase with Codex](../code_modernization.md). It uses five synthetic rows and a fixed reference for four accounts. No external code, accounts, database or COBOL runtime are needed for the offline checks.

## Run offline

Start at the Cookbook root with Python 3.14. [report.py](report.py) uses only the standard library.

```bash
cd examples/codex/reporting_parity
python3 report.py
```

The default draft deliberately fails with exit status 1 and lists three differences. Try the matching rule, then run all the [tests](test_report.py).

```bash
printf 'account away\n' | python3 report.py --check
python3 -m unittest discover -s . -p test_report.py -v
```

The script compares identifiers and formatted decimal strings. `row` rounds each amount before adding it. `account` adds first. Both policies round to the nearest hundredth. `even` breaks ties toward the even digit and `away` breaks ties away from zero. This exercise assumes small, valid decimal inputs and one result per account. It doesn't reproduce the external COBOL program.

Check how the legacy report prints zero before adapting this example. For one account with a single amount of `-0.004`, `row` prints `0.00` and `account` prints `-0.00` under either tie rule. The amounts are equal, but the checker flags the different strings. Match the legacy report's signed-zero convention when you format the new report.

## Run the live diagnosis

Inspect `python3 report.py --prompt` before sending the synthetic data. Use Bash with a current, signed-in [Codex CLI](https://developers.openai.com/codex/cli) and access to `gpt-6.3-astra`. From the example directory, run this command. It consumes your allowance or incurs charges.

```bash
(
  set -o pipefail
  scratch=$(mktemp -d) || exit 1
  trap 'rmdir "$scratch"' EXIT
  python3 report.py --prompt |
    codex exec --ephemeral --sandbox read-only --ignore-user-config \
      --cd "$scratch" --skip-git-repo-check -m gpt-6.3-astra - |
    python3 report.py --check
)
```

The Git check is skipped for the empty temporary directory. The CLI uses a read-only sandbox and ignores user configuration for this run. For other providers or models, check your [non-interactive CLI settings](https://developers.openai.com/codex/non-interactive-mode). The checker accepts two words from standard input. It maps them to local decimal operations. It never executes a generated program.

Expect `All 4 accounts match with rule: account away`. If the pipeline fails, look for a CLI error first. Exit status 2 from the checker means the suggested rule was malformed. A valid rule that disagrees with the reference yields status 1. Keep the reference fixed while diagnosing mismatches.

## Maintain the example

Run the tests above and lint with [uv](https://docs.astral.sh/uv/).

```bash
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff format --check .
```

CI runs the offline tests and Ruff on relevant pull requests and weekly. Repeat the live exercise when the model, CLI, prompt or data changes. This Python sample is a candidate pending an owner and review date.
