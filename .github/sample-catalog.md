# Sample maintenance catalog

[The catalog](sample-catalog.json) tracks maintenance evidence for a subset of
examples. The [publication registry](../registry.yaml) still controls the site.
Adding a candidate does not publish it or commit anyone to supporting it.

Use a unique `entry` for each example and `source` for the primary runnable
file. Paths are relative to the repository root. For sandbox providers the
initial scope is the application-managed example. Record one primary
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
repository root with Python 3.11 or later and `uv`.

```bash
uv run --with jsonschema==4.25.1 python .github/scripts/sample_catalog.py
uv run --with jsonschema==4.25.1 python -m unittest discover -s .github/scripts -p test_sample_catalog.py
```

## Review coverage

The workflow publishes an evidence summary on relevant changes and every
Tuesday. Run these commands locally for the summary and individual records.

```bash
uv run --with jsonschema==4.25.1 python .github/scripts/sample_report.py
uv run --with jsonschema==4.25.1 python .github/scripts/sample_report.py --json
```

A recorded source points the reviewer to the code to check for duplication.
A dependency list helps the reviewer reproduce the setup. Neither establishes
that the sample works. Always review safe defaults, simplicity, public access,
and language coverage by hand. Review dates become overdue the following UTC day.
The report surfaces gaps without blocking a contribution for missing evidence.
