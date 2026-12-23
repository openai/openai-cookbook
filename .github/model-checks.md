# Check retired model IDs

Run `python3 .github/scripts/check_models.py` from the root of a clean checkout
to list matching assignments in tracked examples and articles. This report
also runs weekly. The `--changed` option compares the checked-out tree with
the first parent of `HEAD`. It fails if the number of references to a retired
ID increases in any file. In pull request CI, the first parent of the GitHub
merge commit is the target branch.

Update [the date table](model-shutdowns.json) from the **Affected model**
and **Shutdown date** columns of [API deprecations](https://developers.openai.com/api/docs/deprecations).
The initial snapshot covers 173 model IDs as of December 18, 2026. Add each
exact ID with an ISO date. Check the source for revisions when updating
a sample. Dates take effect at the start of the listed day in UTC.

This is a text check for quoted model assignments and selected Python
environment defaults in Python, JavaScript, TypeScript and fenced Markdown.
For notebooks it checks code and Markdown fences, ignoring saved outputs.
Comments and intentional historical code can match. Review dynamic values,
other languages, moved code and changes that leave counts unchanged by hand.
