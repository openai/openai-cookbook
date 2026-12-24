# Compare two ways to edit code with the Responses API

Give the same prompt and React component to two tools. With `apply_patch`,
the model chooses the file and proposes a diff. With `insert_button`,
your application chooses the insertion point and the model supplies one JSX line.
[Read the walkthrough](../../gpt-5/codex_prompting_guide.md) or see the
[Apply Patch guide](https://developers.openai.com/api/docs/guides/tools-apply-patch).

## Preview and test

Start in the root of an OpenAI Cookbook checkout with [uv](https://docs.astral.sh/uv/)
and Python 3.14. The first run may download packages. The Python example uses
`openai` for the API and `openai-agents` for its in-memory diff parser.
[requirements.txt](requirements.txt) pins both versions. You don't need Node or a Codex installation.

```bash
cd examples/codex/prompting
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python prompting.py
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest -v
```

The first command after `cd` prints the prompt, including the synthetic file.
The tests exercise both tools with local responses. Neither step needs a key.

## Run the live comparison

Use an API project with access to `gpt-6.3-astra`. Set `OPENAI_API_KEY` in your
shell with a secret manager. Don't paste it into the code. From the same
directory, opt in to two billable Responses API calls. Each sends the prompt
and synthetic component, requests at most 2,048 output tokens, and sets
`store=False`. The script never reads a project file for the prompt, writes a
patch to disk, or runs the generated JSX. There are no remote files to clean up.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python prompting.py --live
```

Expect both lines and exit code 0.

```text
apply_patch: verified one Cancel button and no other changes.
insert_button: verified one Cancel button and no other changes.
```

[The script](prompting.py) compares each resulting file with the expected
component, including whitespace. A semantically equivalent edit with different
quotes fails this exercise. If validation fails, check the failing tool's
instructions against the expected line and run the offline tests before retrying.
For an API error, check your project, model access, quota, and connectivity.
Each live retry incurs new usage for requests that run.

## Maintenance

This Python-only sample is a candidate pending an owner and a review date.
The repository runs offline tests and Ruff on relevant pull requests and weekly.
Recheck both live edits after model, SDK, or prompt changes. If support ends,
point readers to the Apply Patch guide and update the walkthrough links.
