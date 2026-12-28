# Sample maintenance catalog

[The catalog](sample-catalog.json) tracks maintenance evidence for a subset of
examples. The [publication registry](../registry.yaml) still controls the site.
Adding a candidate does not publish it or commit anyone to supporting it.

Use a unique `entry` for each example. For a published guide, use its registry
`path` as the `entry`, even when the guide is a Markdown or MDX file under
`articles/`. Set `source` to the primary runnable file. Keep source, dependency
and test files under `examples/`. All paths are relative to the repository root.

For sandbox providers, start with the application-managed example. Record one primary
`guide` on developers.openai.com. Check the link and the fit by hand.

Use `null` for missing evidence. List the default model IDs in `models` and
the files declaring dependencies in `dependencies`, including inline script
metadata. Use `[]` only for a confirmed absence of models or dependencies.
List test files in `tests`. File presence alone says nothing about coverage
or the most recent run.

Start with `stage` set to `candidate`. Confirm a GitHub user or team agreed
to own the sample before setting `owner`. Set `review_by` to the next review
date in UTC. Change the stage to `maintained` after filling in all fields,
testing the sample, and reviewing it with the owner. Use `deprecated` when
retiring it and link to a replacement from the original entry point.

Check the [schema](sample-catalog.schema.json) and local files from the
repository root with `uv` and Python 3.12 or later.

```bash
uv run --project ci --locked python .github/scripts/sample_catalog.py
uv run --project ci --locked python -m unittest discover -s .github/scripts -p test_sample_catalog.py
```

## Review coverage

The workflow publishes an evidence summary on relevant changes and every
Tuesday. Run these commands locally for the summary and individual records.

```bash
uv run --project ci --locked python .github/scripts/sample_report.py
uv run --project ci --locked python .github/scripts/sample_report.py --json
```

A recorded source points the reviewer to the code to check for duplication.
A dependency list helps the reviewer reproduce the setup. Neither establishes
that the sample works. Always review safe defaults, simplicity, public access,
and language coverage by hand. Review dates become overdue the following UTC day.
The report surfaces gaps without blocking a contribution for missing evidence.

### Triage the weekly report

1. Check overdue dates and reviews due within 30 days, including today.
   Confirm who will act on gaps. Leave missing owners and dates unset until
   someone agrees to take responsibility and schedules the next review.
2. Check the [shutdown dates](model-shutdowns.json) for recorded models.
   Run the [lifecycle check](model-checks.md) to find defaults in the code.
   Recheck the sample when a model, API or SDK changes.
3. Review any missing CI paths. The report compares the entry, source, tests
   and dependencies with exact paths and recursive directory filters in
   [example CI](workflows/test-examples.yml), usage budget and translation
   workflows. Check the actual jobs to see which tests ran.
4. Check unlisted Python and Node.js manifests for new samples or missing
   dependencies. Some belong to optional components outside the catalog.
   The list covers `pyproject.toml`, `requirements*.txt` and `package.json`.

### Add offline coverage

Follow the [Python setup guidance](../CONTRIBUTING.md#run-an-example) for Python samples.
Document a clean install and an offline test command in the sample. Include
the runtime version, lockfile when available, expected result and a failure
case. Add the command to the [offline suites](scripts/test_examples.sh) or
the relevant existing workflow. Include the sample directory and any shared
inputs in its pull request filters. Keep live calls opt-in. Never run commands
read from the catalog.
