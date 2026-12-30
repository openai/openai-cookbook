# Modernizing your codebase with Codex

A reporting job has been rewritten. It runs successfully, the grand total looks plausible, and individual accounts are off by a cent. How do you find the rule that changed?

In this walkthrough, you'll use Codex to diagnose a small reporting discrepancy. Then you'll use the same approach to plan a migration in a COBOL repository. The executable example uses synthetic data. You can run it without a mainframe, a database, or access to a production system.

## Run a parity check

A parity check feeds the same input to two implementations and compares the observable results. If you can't run the legacy implementation locally, start with a reviewed snapshot of its output. Keep that reference separate from the new implementation.

### Reproduce the failure

The [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/codex/reporting_parity/report.py) compares five synthetic rows with a fixed reference for four accounts. It uses only the standard library and needs no COBOL runtime or external accounts.

From the root of a Cookbook checkout, run these commands with Python 3.14.

```bash
cd examples/codex/reporting_parity
python3 report.py
```

The draft rounds each input to the nearest hundredth before adding it to the account total. For exact ties, it rounds to the even digit. The script should exit with status 1 and write three differences to standard error.

```text
0001: expected 1.01, got 1.00
0002: expected -1.01, got -1.00
0003: expected 0.01, got 0.00
```

The first two discrepancies cancel out if you only compare the sum. The third comes from two amounts of `0.004`. Rounding them individually loses both fractions. Adding them first gives `0.008`, which rounds to `0.01`. A fourth account already matches and should stay unchanged.

### Ask Codex to identify the rule

Run `python3 report.py --prompt` to inspect the task and the synthetic records. It asks Codex to decide **when to round** and **how to break ties**. The checker accepts only those two choices and applies them to the original rows. It never runs model-generated code.

For the live diagnosis, use Bash and a current, signed-in [Codex CLI](https://developers.openai.com/codex/cli). From the same directory, run the following command. It uses your Codex allowance or incurs API charges.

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

[`codex exec`](https://developers.openai.com/codex/non-interactive-mode) runs in an empty temporary directory with a read-only sandbox. It reads the prompt from standard input and sends the answer to the checker. If the tested model is unavailable, choose one you can access. The command skips the Git check and ignores user configuration for this run. For other providers or models, check your [non-interactive CLI settings](https://learn.chatgpt.com/docs/non-interactive-mode).

If the pipeline fails, look for a CLI error first. Exit status 2 from the checker means the suggested rule was malformed. A valid rule that disagrees with the reference yields status 1. Keep the reference fixed while diagnosing mismatches.

### Verify the result independently

The matching rule is `account away`. Sum by account first. Round to the nearest hundredth, resolving exact ties away from zero. That turns `1.005` into `1.01` and `-1.005` into `-1.01`.

You can verify this locally without Codex.

```bash
printf 'account away\n' | python3 report.py --check
```

Expect `All 4 accounts match with rule: account away`. Try `row away` as a control. It fixes both ties but leaves account `0003` wrong. The [tests](https://github.com/openai/openai-cookbook/blob/main/examples/codex/reporting_parity/test_report.py) check all four combinations, missing and extra accounts, and changes in formatting.

The script compares identifiers and formatted decimal strings. `row` rounds each amount before adding it. `account` adds first. Both policies round to the nearest hundredth. `even` breaks ties toward the even digit and `away` breaks ties away from zero. This exercise assumes small, valid decimal inputs and one result per account. It doesn't reproduce the external COBOL program.

Check how the legacy report prints zero before adapting this example. For one account with a single amount of `-0.004`, `row` prints `0.00` and `account` prints `-0.00` under either tie rule. The amounts are equal, but the checker flags the different strings. Match the legacy report's signed-zero convention when you format the new report.

This rule matches the synthetic reference. A real migration needs evidence from the original program for the actual input ranges, precision, encodings and error behavior.

## Apply the method to a COBOL pilot

The [COBOL benchmark suite](https://github.com/sentientsergio/COBOL-Legacy-Benchmark-Suite) provides an example of a larger reporting flow. It is independent of the Python exercise. The job [`RPTPOS.jcl`](https://github.com/sentientsergio/COBOL-Legacy-Benchmark-Suite/blob/c4d72b4ab04e348f7046f1ce6f2dceb0ffb7dbf5/src/jcl/batch/RPTPOS.jcl) names [`RPTPOS00`](https://github.com/sentientsergio/COBOL-Legacy-Benchmark-Suite/blob/c4d72b4ab04e348f7046f1ce6f2dceb0ffb7dbf5/src/programs/batch/RPTPOS00.cbl) as the program for `STEP01`. That's a starting point for tracing the flow. It doesn't tell you how a particular production scheduler runs it.

Use an execution plan (ExecPlan) to keep the pilot small enough to verify. Begin with read-only discovery in a trusted checkout. Review local scripts, tool permissions and data handling before allowing writes or running jobs. In the prompts below, adapt the paths to your project.

![Five phases of a modernization pilot, from selecting the flow to sharing the verified approach.](../../../images/code-modernization-phases.png)

| File | Question it answers |
| --- | --- |
| `pilot_execplan.md` | What's in scope, who reviews it, and how do we know it's done? |
| `pilot_reporting_overview.md` | Which jobs, programs, copybooks and data sources determine today's behavior? |
| `pilot_reporting_design.md` | Which interface, records and business rules must the replacement preserve? |
| `pilot_reporting_validation.md` | Which inputs and outputs will we compare, and what did the checks show? |

### Set up repository instructions

Place shared [`AGENTS.md` instructions](https://developers.openai.com/codex/agent-configuration/agents-md) at the repository root. The interactive CLI's `/init` command can help draft them. Review the result and point Codex to the planning convention you use. For example, the following entry refers to an optional `.agent/PLANS.md` file.

```markdown
For reporting migrations, read .agent/PLANS.md before proposing an execution plan.
Use synthetic or approved test data. Never run production jobs.
Keep the reference outputs unchanged when fixing a mismatch.
```

The [archived execution plan example](https://developers.openai.com/cookbook/articles/codex_exec_plans) shows a longer template. For a small change, keep only the sections that help a reviewer make a decision.

### 1. Pick one flow

Look for a job with known inputs, observable outputs and a safe way to reproduce both. Ask Codex to trace what it can establish from the repository.

```text
Inspect the reporting jobs without running them or editing files. Propose
two bounded migration candidates. For each, identify the JCL step, program,
copybooks, inputs, outputs, and any dependencies you can't verify. Link to
the source for each claim. Recommend the flow with the clearest parity test.
```

![An example candidate reporting flow and the scope proposed for the pilot.](../../../images/pilot-candidate.png)

After selecting the flow, ask Codex to draft `pilot_execplan.md`. Name the owner of the decision, the exact outputs to compare and the conditions that would stop the pilot. Record any missing access or undocumented behavior.

### 2. Trace the current behavior

```text
Draft pilot_reporting_overview.md for the selected flow. Trace the job
from each input through its program and copybooks to each output. Diagram
the read and write steps. Cite the fields that control signs, precision,
rounding, sorting, rejected rows and return codes. List assumptions and
questions separately from evidence in the repository.
```

![Example diagram tracing a reporting job through programs and data files.](../../../images/pilot-flow-diagram.png)

Have an operator confirm which job steps run, how files arrive and what happens on a retry. Check whether a repeated run overwrites a report, appends duplicate rows or triggers another system.

### 3. Define the contract and tests

Capture the external behavior before choosing the new architecture. A batch replacement may need a file layout and a return-code table. If you're adding an HTTP service, document the request and response schemas in `modern/openapi/pilot.yaml`.

![Example OpenAPI specification for a reporting interface.](../../../images/pilot-yaml.png)

```text
Using the approved overview, draft pilot_reporting_design.md and
pilot_reporting_validation.md. Map each legacy field to its replacement.
Specify input encoding, scale, sign, output order and error behavior.
For each contract rule, include a normal case and a boundary case. Name
the reference data source and a comparison command. Flag unknown commands.
```

Build a failing test in `modern/tests/pilot_parity_test.py` before implementing the replacement. Include a negative control, such as a changed sign or a missing account, to prove that the comparison catches the discrepancy. If no trusted reference is available, record the gap and leave the comparison unverified.

### 4. Implement and compare

Run both paths against the same approved test data in isolated environments. Redirect writes to separate test destinations. Disable downstream notifications and external side effects. If the original job can't run safely, compare against a reviewed snapshot and record its source revision.

```text
Implement the smallest part of the approved design that can pass the
first parity test. Keep the fixtures and comparison rules fixed. On failure,
trace one mismatched record through both implementations. Explain the first
point of divergence and propose a focused fix. Rerun the negative control
and report any cases you couldn't exercise.
```

Compare identifiers and record counts before totals. If records can repeat, compare their multiplicity too. Check formatting and ordering when downstream consumers depend on them. Only normalize a difference if the contract allows it. Record the commands, revisions, outcomes and remaining gaps in the validation document.

### 5. Reuse what the pilot proved

Update `pilot_execplan.md` with the evidence, decisions and unresolved risks. Ask the reviewer whether the migration is ready for another pilot. A passing fixture alone doesn't establish production readiness.

```text
Extract a reusable execution plan template from the verified pilot.
Keep the discovery prompts, comparison procedure and stopping conditions.
Replace project-specific names with placeholders. Identify which checks
need a new reference before another team can reuse them.
```

![A possible project layout for the plan, reporting documents, implementation and parity tests.](../../../images/pilot-folder-structure.png)

The [original walkthrough](https://github.com/openai/openai-cookbook/blob/3e4ad91342e3c558d0156b7102ef1695cc6bfc82/examples/codex/code_modernization.md) includes more prompts for design documents, API specifications and handoff. For the executable example, return to [Run a parity check](#run-a-parity-check).

## Run the offline tests and lint checks

Run these commands from [`examples/codex/reporting_parity`](https://github.com/openai/openai-cookbook/tree/main/examples/codex/reporting_parity). The lint checks require [uv](https://docs.astral.sh/uv/).

```bash
python3 -m unittest discover -s . -p test_report.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

CI runs the offline tests and Ruff on relevant pull requests and weekly. Repeat the live exercise when the model, CLI, prompt or data changes.
