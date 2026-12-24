# Check for upcoming and past model shutdowns

Run `python3 .github/scripts/check_models.py` from the root of a clean checkout
to list matching assignments in tracked examples and articles. The weekly
workflow runs the same check. Both warn about model IDs scheduled to shut
down in the next 30 days, including day 30. On the shutdown date, the check
counts the ID as retired.

In pull requests, `--changed` compares each file with the first parent of
`HEAD`, the target branch of the GitHub merge commit. It reports only
increases in the number of references to each model in that file. Upcoming
shutdowns raise warnings in GitHub Actions. An increase for a retired model
fails the check.

Update [the date table](model-shutdowns.json) from the **Affected model**
and **Shutdown date** columns of [API deprecations](https://developers.openai.com/api/docs/deprecations).
The initial snapshot covers 173 model IDs as of December 18, 2026. Add each
exact ID with an ISO date. Check the source for revisions when updating
a sample. Dates take effect at the start of the listed day in UTC.

The check looks for quoted model assignments in Python, JavaScript, TypeScript
and fenced Markdown. It also checks literal defaults in Python calls such as
`os.getenv("OPENAI_TTS_MODEL", "model-id")` and `os.environ.get("MODEL", "model-id")`.
For notebooks, it scans code and Markdown fences and skips saved outputs.

In tracked `.env.example` files, the check reads single-line model settings
such as `OPENAI_TTS_MODEL=model-id`. It accepts quoted or unquoted IDs and skips
commented settings. It never loads these files into the environment.

Comments in source code and intentional historical examples can match. Review
dynamic values, other languages, moved code and changes that leave counts
unchanged by hand.
