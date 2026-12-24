# Review a Codex plan before writing files

Check the planning example in [Iterating development workflows with Codex](../iterating-development-workflows-with-codex.md). This fixture models a four-phase to-do list app. It doesn't build the app or install a skill.

## Start offline

From a Cookbook checkout with Python 3.14, run the first command to enter this directory. The Python code uses only the standard library.

```bash
cd examples/codex/workflow_review
python3 review_plan.py --check < proposal.txt
```

Expect exit status 1. The [proposal](proposal.txt) omits `PLANS.md` and `harness/build-log.md` and includes a context record before phase 00 starts. To see a passing result offline, paste the six paths from the walkthrough into `python3 review_plan.py --check` and send EOF. You can also run the tests below.

Run `python3 review_plan.py` to see the exact prompt, including the synthetic data. The project rules and expected paths are in [review_plan.py](review_plan.py). Keep the expected paths independent of the model's answer.

## Run the live correction

Use Bash and a signed-in [Codex CLI](https://developers.openai.com/codex/cli) with access to `gpt-6.3-astra`. This step consumes your Codex allowance or incurs API charges. Stay in this directory.

```bash
(
  set -o pipefail
  scratch=$(mktemp -d) || exit 1
  trap 'rmdir "$scratch"' EXIT
  python3 review_plan.py |
    codex exec --ephemeral --sandbox read-only --ignore-user-config \
      --cd "$scratch" --skip-git-repo-check -m gpt-6.3-astra - |
    python3 review_plan.py --check
)
```

Codex reads the prompt from standard input. It runs in a fresh empty directory with a read-only sandbox and skips the Git check for that directory. The command ignores user configuration for this run. If your setup relies on a custom provider or model, check the [CLI configuration](https://developers.openai.com/codex/non-interactive-mode) and select a model you can use. The tested command uses the default provider.

The final response goes to the checker as data. The checker prints the six proposed paths only if every required path appears exactly once, without extra lines. A match doesn't validate file contents or authorize changes. If the check fails, first look for a CLI error on standard error. Otherwise inspect the proposed output and compare it with the walkthrough. The shell removes the temporary directory on exit if it is still empty.

## Verify changes

```bash
python3 -m unittest discover -s . -p test_review_plan.py -v
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --python 3.14 --with ruff==0.17.8 ruff format --check .
```

CI runs the offline tests and Ruff on relevant pull requests and weekly. The lint commands require [uv](https://docs.astral.sh/uv/). Repeat the live run when the CLI, model, prompt or planning rules change. This Python candidate still needs a maintainer and review date.
