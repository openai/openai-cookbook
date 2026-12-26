# Check for upcoming and past model and API shutdowns

From the root of a clean checkout, run
`uv run --python 3.14 python .github/scripts/check_models.py` to list matching
references in tracked examples and articles. The check warns about shutdowns in the next 30 days, including
day 30. On the shutdown date, it counts the model or API as retired. Use
`--all-upcoming` to include later shutdowns, as the weekly workflow does.

In pull requests, `--changed` compares each file with the first parent of
`HEAD`, the target branch of the GitHub merge commit. It reports only
increases in the number of references to each model or API in that file.
An increase for a retired model or API fails the check.

## What the check covers

- In Python, the check looks for model settings, function and CLI defaults,
  and calls such as `os.getenv("OPENAI_TTS_MODEL", "model-id")`. It can follow
  a string constant assigned once at module level in the same code block.
  Multiple uses of the same literal count once.
- In JavaScript and TypeScript, the check looks for quoted model assignments
  and defaults such as `process.env.OPENAI_MODEL ?? "model-id"`.
- For Markdown and notebooks, it scans fenced code and notebook code cells.
  It skips saved outputs and prose. Incomplete snippets and notebook magics
  use text matching when Python parsing fails.
- The check reads model settings in TOML and single-line settings in YAML
  and tracked `.env.example` files. It never loads them into the environment.
  For JSON, it checks nested model settings in files with `config`, `settings`,
  `example` or `sim` as a filename component, such as `app.config.json` or
  `sim_cs_refund.json`. This limits matches in recorded data.
- For APIs, it checks literal OpenAI paths and common SDK calls such as
  `client.beta.threads.runs.create()`. See `API_SHUTDOWNS` in the
  [checker](scripts/check_models.py) for the endpoints covered.

## How to review a match

Check the exact model ID or endpoint in the
[API deprecations table](https://developers.openai.com/api/docs/deprecations).
Verify the replacement supports the sample's parameters and tools before
switching. For example, migrating from the Assistants API requires changes
to how the sample [manages state](https://developers.openai.com/api/docs/assistants/migration).
Keep intentionally stale inputs such as the Codex repair fixtures intact.
Review comments in text matches, dynamic values, other languages, moved code
and changes that leave counts unchanged by hand.

When OpenAI announces a shutdown, add the exact model ID and ISO date to
[the model table](model-shutdowns.json), or update `API_SHUTDOWNS` for an
endpoint. Dates take effect at the start of the listed day in UTC. Run
`uv run --python 3.14 python -m unittest discover -s .github/scripts -p test_check_models.py`
to check the rules.
